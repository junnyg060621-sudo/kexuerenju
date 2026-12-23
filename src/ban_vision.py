from src.features import countdown, model, region_score, ring

from dataclasses import dataclass
import json
from pathlib import Path

import cv2
import numpy as np

from src.ban_engine import Tile, Observation
from src.ban_tracking import SelectionMarker, TopAnchors
from src.ban_counter import FractionCounter


def read_image(path):
    image = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"无法读取图片：{path}")
    return image


def rect_pixels(rect, width, height):
    x, y, w, h = rect
    return round(x*width), round(y*height), round(w*width), round(h*height)


def crop(image, rect):
    x, y, w, h = rect_pixels(rect, image.shape[1], image.shape[0])
    return image[y:y+h, x:x+w]


def score_patch(image, template):
    if image.size == 0 or template.size == 0:
        return -1.0
    resized = cv2.resize(image, (template.shape[1], template.shape[0]))
    # 绝对色差与结构相关性同时使用，避免纯色模板的 NCC=1。
    delta = np.mean(np.abs(resized.astype(np.float32)-template.astype(np.float32))) / 255
    if float(template.std()) < 5:
        return float(1 - delta)
    correlation = cv2.matchTemplate(resized, template, cv2.TM_CCOEFF_NORMED)[0, 0]
    return float(.7 * correlation + .3 * (1-delta))


def portrait_vector(image):
    image = cv2.resize(image, (64, 64))
    # 固定遮罩避开左上等级、顶端文字、底部星级；不能消除所有按键文字。
    values = image[19:52, 14:53].astype(np.float32)
    values -= values.mean()
    return values.ravel() / max(float(np.linalg.norm(values)), 1e-6)


def icon_feature(patch):
    # 压低官网原图和游戏缩放、描边造成的像素偏差。
    values = cv2.resize(patch, (12, 10), interpolation=cv2.INTER_AREA).astype(np.float32)
    values -= values.mean()
    return values.ravel() / max(float(np.linalg.norm(values)), 1e-6)


def face_structure(features):
    # 分通道去掉平均色，减少同色头发、衣服对五官结构匹配的影响。
    colors = features.reshape(-1, 120, 3)
    centered = (colors - colors.mean(axis=1, keepdims=True)).reshape(-1, 360)
    return centered / np.maximum(np.linalg.norm(centered, axis=1, keepdims=True), 1e-6)


class PortraitMatcher:
    def __init__(self, catalog):
        self.ids = [ninja.id for ninja in catalog.entries]
        self.official_only = True
        icons = [cv2.resize(read_image(catalog.official_icon(n)), (60, 60)) for n in catalog.entries]
        # 漂泊浪客在游戏中的脸比标准头像小，按官网原图生成多尺度参照。
        self.wanderer = []
        if "A-110" in self.ids:
            gray = cv2.cvtColor(icons[self.ids.index("A-110")], cv2.COLOR_BGR2GRAY)
            self.wanderer = [cv2.GaussianBlur(cv2.resize(gray, (s,s)), (5,5), .85)[20:47,14:49]
                             for s in (50,52,54,56,58)]
        # 截图中的金框宽度、行定位误差会改变脸部相对位置。同一忍者的不同对齐方式合并计分。
        primary = ((59,2,2), (58,3,3), (58,2,3), (59,2,3), (61,0,1), (59,2,1))
        # 部分官网头像的脸比游戏卡片偏下，首次未命中再扩大对齐范围。
        extra = ((60,1,-2), (59,2,-1), (59,2,0), (59,3,2),
                 (59,1,2), (59,2,4), (60,1,3), (58,3,1))
        aligned = np.stack([icon_feature(cv2.resize(icon, (size,size))[21-y:51-y,16-x:52-x])
                            for size,x,y in primary + extra for icon in icons])
        self.icon_vectors = aligned[:len(primary)*len(icons)]
        self.structure_vectors = face_structure(aligned)
        self.face_windows = [cv2.resize(icon, (60,60))[13:47,18:46] for icon in icons]
        self.icon_faces = [TopAnchors.face(cv2.copyMakeBorder(icon,2,2,2,2,cv2.BORDER_REPLICATE))
                           for icon in icons]

    def _winner(self, scores, threshold, margin):
        best = np.argsort(scores)[-2:]
        index = int(best[-1])
        score = float(scores[index])
        accepted = score >= threshold and score - float(scores[best[-2]]) >= margin
        return (self.ids[index] if accepted else None), score

    def match(self, image, threshold=.83, margin=.08):
        card = cv2.resize(image, (64,64))
        patch = card[21:51,16:52]
        feature = icon_feature(patch)
        scores = (self.icon_vectors @ feature).reshape(-1,len(self.ids)).max(axis=0)
        official = self._winner(scores, threshold, margin)
        if official[0] is None:
            aligned = self.structure_vectors @ face_structure(feature)[0]
            official = self._winner(aligned.reshape(-1,len(self.ids)).max(axis=0), threshold, margin)
        if official[0] is None and self.wanderer:
            region = cv2.cvtColor(card[16:59,9:61], cv2.COLOR_BGR2GRAY)
            score = max(float(cv2.matchTemplate(region, ref, cv2.TM_CCOEFF_NORMED).max())
                        for ref in self.wanderer)
            if score >= max(.83, threshold):
                return "A-110", score
        return official

    def match_selected(self, image):
        patch = TopAnchors.face(image)
        def compare(templates):
            scores = np.array([score_patch(patch, reference) for reference in templates])
            return self._winner(scores, .90, .12)
        direct = compare(self.icon_faces)
        if direct[0] or len(self.face_windows) != len(self.ids):
            return direct
        # Search a small shift inside the unoccluded part of the selected card.
        sample = cv2.resize(image, (64,64), interpolation=cv2.INTER_AREA)[21:41,26:41]
        scores = np.array([cv2.minMaxLoc(cv2.matchTemplate(window,sample,
                            cv2.TM_CCOEFF_NORMED))[1] for window in self.face_windows])
        robust = self._winner(scores, .85, .13)
        if robust[0]:
            return robust
        # Require agreement of both the direct and shift-tolerant tests.
        direct_scores = np.array([score_patch(patch, ref) for ref in self.icon_faces])
        left = self._winner(direct_scores, .86, .16)
        right = self._winner(scores, .91, .05)
        return right if left[0] and left[0] == right[0] else (None, direct[1])


@dataclass
class Calibration:
    directory: Path
    data: dict
    templates: dict

    @property
    def supported_totals(self):
        reader = self.templates.get("fraction_counter")
        return reader.totals if reader is not None else frozenset(self.templates.get("free_slots", {}))

    @classmethod
    def builtin(cls):
        values = model()
        return cls(Path(__file__).parent, values["geometry"], {
            "phase": values["phase"], "confirm": values["confirm"],
            "fraction_counter": FractionCounter(), "selection_outline": ring()
        })


class BanVision:
    def __init__(self, catalog, calibration, count=None):
        self.matcher = PortraitMatcher(catalog)
        self.profile = calibration
        self.count = count
        self.selection_marker = SelectionMarker(calibration.templates["selection_outline"])
        self.top_tracker = TopAnchors()
        if count is not None and count not in calibration.supported_totals:
            raise ValueError(f"校准包缺少 {count} 个 Ban 位的计数模板，请采集该段位")
        self.previous_strip = None
        self.stable_since = None
        self.previous_tiles = []
        self.outside_count = 0
        self.phase_count = 0
        self.missing_since = None
        self.diagnostics = {}

    def _region_match(self, image, name):
        return region_score(crop(image, self.profile.data[name]["rect"]), self.profile.templates[name]) >= (.972 if name == "confirm" else self.profile.data["marker_threshold"])

    def phase_visible(self, frame):
        return self._region_match(frame.image[:, :, :3], "phase")

    def locate_cards(self, image):
        """固定列，按每列金色边框寻找完整卡片；不接受被截断的上下半张。"""
        data = self.profile.data
        height, width = image.shape[:2]
        vx, vy, vw, vh = rect_pixels(data["viewport"], width, height)
        cx, _, cw, ch = rect_pixels(data["first_card"], width, height)
        step = data["column_step"] * width
        hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
        gold = cv2.inRange(hsv, (10, 45, 65), (40, 255, 255))
        # 同时要求四条边，不能把金色头发/星级的横线当成卡片上缘。
        edge_radius = max(1, round(ch * .01))
        edge_kernel = np.ones((2*edge_radius+1, 2*edge_radius+1), np.uint8)
        gold = (cv2.dilate(gold, edge_kernel) > 0).astype(np.float32)
        column_rows, gap_rows = [], []
        for column in range(8):
            x = round(cx + column*step)
            horizontal = gold[:, x:x+cw].mean(axis=1)
            vertical = (gold[:, x] + gold[:, x+cw-1]) / 2
            sums = np.concatenate(([0], np.cumsum(vertical)))
            sides = (sums[ch:]-sums[:-ch]) / ch
            # 星级与像素缩放使卡片底边相差约 1～2 像素，在局部范围找边。
            local_edges = cv2.dilate(horizontal[:, None], np.ones((2*edge_radius+3, 1), np.uint8))[:, 0]
            top_edge, bottom_edge = horizontal[:height-ch+1], local_edges[ch-1:]
            combined = .5*sides + .25*(top_edge+bottom_edge)
            column_rows.append(np.minimum.reduce((combined, top_edge, bottom_edge)))
            if column < 7:
                gap_start = x+cw+edge_radius
                gap_end = round(cx+(column+1)*step)-edge_radius
                if gap_end > gap_start:
                    gap_rows.append(gold[:height-ch+1, gap_start:gap_end].mean(axis=1))
        # 红色禁用覆盖层会遮住少数卡片边缘，以多数列的完整边框定位。
        # 单个被遮挡头像仍需单独识别，不能因整行定位成功就允许点击。
        rows = np.median(np.stack(column_rows), axis=0)
        if gap_rows:
            # 游戏面板的金色分隔线贯穿列间空隙，卡片上边缘不会。
            rows[np.median(np.stack(gap_rows), axis=0) > .6] = 0
        candidates = np.argsort(rows)[::-1]
        tops = []
        for y in candidates:
            if rows[y] < .72:
                break
            if y < vy or y + ch > vy + vh:
                continue
            if all(abs(y-other) > ch*.8 for other in tops):
                tops.append(int(y))
        return [(round(cx + col*step), top, cw, ch) for top in sorted(tops) for col in range(8)]

    def _edge_rows(self, image, tiles):
        """用相邻完整行校正边缘误检，保留完整的脸部匹配区。"""
        data = self.profile.data
        _, top, _, height = rect_pixels(data["viewport"], image.shape[1], image.shape[0])
        rows = [tiles[i:i+8] for i in range(0, len(tiles), 8)]
        if len(rows) < 2:
            return tiles
        w, h = tiles[0].size
        for a, b in zip(rows, rows[1:]):
            pitch = b[0].center[1] - a[0].center[1]
            if not 1.26*h <= pitch <= 1.37*h:
                continue
            if any(sum(t.identity is not None for t in row) < 2 for row in (a,b)):
                continue
            for cy in (a[0].center[1]-pitch, b[0].center[1]+pitch):
                y = cy-h//2
                clipped = max(top-y, y+h-top-height)
                if not 0 < clipped <= h*.19 or y < 0 or y+h > len(image):
                    continue
                # 不替换已有可靠识别的行；只修正分隔线造成的空行。
                nearby = [t for t in tiles if abs(t.center[1]-cy) < h]
                if any(t.identity or t.selected is True for t in nearby):
                    continue
                # 列坐标缩放取整可能偏一像素，整行共用同一修正量。
                for dx in (0, 1, -1):
                    edge = []
                    for t in a:
                        x = t.center[0]-w//2+dx
                        patch = image[y:y+h, x:x+w]
                        key, score = self.matcher.match(patch, data["portrait_threshold"], data["portrait_margin"])
                        selected = self.selection_marker.match(patch, key is not None)
                        edge.append(Tile(key, (x+w//2,cy), selected, score, size=(w,h)))
                    if len({t.identity for t in edge if t.identity}) < 3:
                        continue
                    tiles = [t for t in tiles if abs(t.center[1]-cy) >= h] + edge
                    tiles.sort(key=lambda t: (t.center[1],t.center[0]))
                    break
            break
        return tiles

    def reset_motion(self):
        # 失焦前的静止时间不能用于授权点击，保留本局置顶头像参照。
        self.previous_strip = None
        self.stable_since = None
        self.missing_since = None
        self.previous_tiles = []

    def observe(self, frame):
        image = frame.image[:, :, :3]
        data = self.profile.data
        phase_score = region_score(crop(image, data["phase"]["rect"]), self.profile.templates["phase"])
        phase = phase_score >= data["marker_threshold"]
        self.diagnostics = {"phase_score": round(phase_score, 4), "phase_threshold": data["marker_threshold"]}
        if not phase:
            if self.missing_since is None:
                self.missing_since = frame.timestamp
            self.previous_strip = None
            self.previous_tiles = []
            self.stable_since = None
            outside = frame.timestamp-self.missing_since >= .18
            if outside:
                self.previous_tiles = []
                self.top_tracker.outside()
            # 短暂遮挡只暂停输入，不误当成新一局。
            return Observation(frame.timestamp, False if outside else None, None, False)
        self.missing_since = None
        self.top_tracker.enter(frame.timestamp)
        strip = cv2.resize(crop(image, data["viewport"]), (320, 160)).astype(np.float32)
        difference = float(np.abs(strip-self.previous_strip).mean()) if self.previous_strip is not None else 255
        if difference > 2.5:
            self.stable_since = frame.timestamp
        self.previous_strip = strip
        cards = self.locate_cards(image)
        # 对于约 10 fps 的画面，两帧完整行位置相同且内容近乎不变时无需再等一帧。
        stationary = (len(cards) >= 16 and cards == self.previous_tiles and difference < 1.5
                      and self.top_tracker.anchors is not None)
        self.previous_tiles = cards
        stable = self.stable_since is not None and frame.timestamp-self.stable_since >= (.08 if stationary else .12)
        timer_crop = crop(image, data["countdown"]["rect"])
        timer_crop = cv2.resize(timer_crop, (128, 90), interpolation=cv2.INTER_AREA)
        remaining, timer_score, partial = countdown(timer_crop)
        total_slots = None
        counter_crop = crop(image, data["counter_reader"]["rect"])
        reading = self.profile.templates["fraction_counter"].read(counter_crop, stable=stable)
        free_slots, total_slots, counter_score = reading.free, reading.total, reading.score
        actual_count = total_slots or self.count
        portraits, recognized = [], []
        for index, (x, y, w, h) in enumerate(cards):
            tile = image[y:y+h, x:x+w]
            identifier, confidence = self.matcher.match(tile, data["portrait_threshold"], data["portrait_margin"])
            selected = self.selection_marker.match(tile, identifier is not None)
            if (selected is True and identifier is None and stable and len(cards) >= 8 and
                    self.top_tracker.anchors is None and self.top_tracker.can_seed and
                    free_slots is not None and actual_count is not None and index < actual_count-free_slots):
                identifier, confidence = self.matcher.match_selected(tile)
            portraits.append(tile)
            recognized.append((identifier, confidence, selected))
        top = actual_count is not None and self.top_tracker.observe(
            portraits, [entry[0] for entry in recognized], [entry[2] for entry in recognized],
            free_slots, actual_count, frame.timestamp, stable, score_patch)
        tiles = []
        for index, ((x, y, w, h), (identifier, confidence, selected)) in enumerate(zip(cards, recognized)):
            previous = self.top_tracker.keys[index] if top and index < len(self.top_tracker.keys) else None
            if selected is True and identifier is None and previous in self.matcher.ids:
                identifier = previous
            tiles.append(Tile(identifier, (x+w//2, y+h//2), selected, confidence, previous, (w, h)))
        if stable and not top and self.top_tracker.anchors is not None:
            tiles = self._edge_rows(image, tiles)
        self.diagnostics.update(timer_score=round(timer_score, 4), timer_lower_only=partial,
                                counter_score=round(counter_score, 4), total_slots=total_slots,
                                top_votes=self.top_tracker.votes,
                                visible_tiles=[{"id": tile.identity, "previous": tile.previous,
                                                "selected": tile.selected, "confidence": round(tile.confidence, 4)}
                                               for tile in tiles])
        return Observation(frame.timestamp, True, remaining, stable, tuple(tiles), top,
                           self._region_match(image, "confirm"), free_slots, total_slots)
