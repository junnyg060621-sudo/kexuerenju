from src.features import scan
"""加载页识别、圆形秘卷截取及左右 1/2/3 出场顺序绑定。"""
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import logging
import threading

import cv2
import numpy as np

from src.capture import Frame
from src.entry_scrolls import read_entry_scrolls, same_entry


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class LoadingScrolls:
    left: tuple[np.ndarray, ...]
    right: tuple[np.ndarray, ...]
    ranks: tuple[int | None, ...]
    centers: tuple[tuple[int, int], ...]
    layout: str = "team"

    def current(self):
        # 六人页已按 1/2/3 排好，两侧首局只取一号，不能取屏幕最左卡片。
        ranks = (1, 1) if self.layout == "team" else self.ranks
        return self.left[:1], self.right[:1], ranks


@lru_cache(maxsize=1)
def _templates():
    from src.features import model
    return model()["loading"]


def _circular_icon(image, cx, cy, radius=24):
    """保留圆形内部，圆外透明；画面边缘允许少量裁切。"""
    size = 2 * radius + 1
    icon = np.zeros((size, size, 4), dtype=np.uint8)
    h, w = image.shape[:2]
    x0, y0 = cx - radius, cy - radius
    x1, y1, x2, y2 = max(0, x0), max(0, y0), min(w, cx + radius + 1), min(h, cy + radius + 1)
    if x2 <= x1 or y2 <= y1:
        return icon
    icon[y1-y0:y2-y0, x1-x0:x2-x0, :3] = image[y1:y2, x1:x2, :3]
    alpha = np.zeros((size, size), dtype=np.uint8)
    cv2.circle(alpha, (radius, radius), radius, 255, -1, cv2.LINE_AA)
    icon[y1-y0:y2-y0, x1-x0:x2-x0, 3] = alpha[y1-y0:y2-y0, x1-x0:x2-x0]
    return icon


def _icon_difference(first: LoadingScrolls, second: LoadingScrolls) -> float:
    """只比较圆内图案，忽略圆外人物背景和圆框闪光。"""
    differences = []
    for a, b in zip(first.left + first.right, second.left + second.right):
        if a.shape != b.shape:
            return float("inf")
        h, w = a.shape[:2]
        yy, xx = np.ogrid[:h, :w]
        mask = (xx - w // 2)**2 + (yy - h // 2)**2 <= (min(h, w) * 0.36)**2
        mask &= (a[:, :, 3] > 200) & (b[:, :, 3] > 200)
        if not mask.any():
            return float("inf")
        differences.append(float(np.abs(a[:, :, :3].astype(np.int16) - b[:, :, :3].astype(np.int16))[mask].mean()))
    return max(differences, default=float("inf"))


def _read_round_scrolls(image, scale, templates):
    """换人双人加载页直接提供本轮两个秘卷，不依赖六人缓存或忍者 OCR。"""
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    region = gray[490:min(image.shape[0], 800), 650:915]
    scores = scan(region, templates["round_vs"])
    _, score, _, location = cv2.minMaxLoc(scores)
    if score < 0.75:
        return None
    dx, dy = location[0] + 650 - 690, location[1] + 490 - 560
    if abs(dx) > 24:
        return None
    white = (image.min(axis=2) > 175).astype(np.uint8) * 255
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    gold = (hsv[:, :, 0] >= 10) & (hsv[:, :, 0] <= 42) & (hsv[:, :, 1] >= 70) & (hsv[:, :, 2] >= 90)
    icons, ranks, centers = [], [], []
    yy, xx = np.mgrid[-38:39, -38:39]
    ring = (xx * xx + yy * yy >= 32**2) & (xx * xx + yy * yy <= 37**2)
    for nominal_x in (167, 1451):
        cx, cy = nominal_x + dx, 457 + dy
        # 小幅定位圆框，避免两张参考图中几像素的缩放/动画差异裁掉边缘。
        best = (0.0, cx, cy)
        for sy in range(cy - 4, cy + 5):
            for sx in range(cx - 4, cx + 5):
                tile = gold[sy-38:sy+39, sx-38:sx+39]
                if tile.shape != ring.shape:
                    continue
                score = float(tile[ring].mean())
                if score > best[0]:
                    best = (score, sx, sy)
        if best[0] < 0.28:
            return None
        _, icon_x, icon_y = best
        icons.append(_circular_icon(image, icon_x, icon_y, radius=38))
        centers.append((round(icon_x / scale), round(icon_y / scale)))
        rank_region = white[299+dy:424+dy, cx-57:cx+58]
        rank_scores = [float(scan(rank_region, templates[f"round_rank{rank}"]).max()) for rank in (1, 2, 3)]
        order = np.argsort(rank_scores)
        # 双人页已明确本轮上场者；按键提示遮住序号时也不能丢弃可靠秘卷。
        known_rank = rank_scores[order[-1]] >= 0.65 and rank_scores[order[-1]] - rank_scores[order[-2]] >= 0.10
        ranks.append(int(order[-1]) + 1 if known_rank else None)
    return LoadingScrolls((icons[0],), (icons[1],), tuple(ranks), tuple(centers), "round")


def read_loading_scrolls(frame: Frame) -> LoadingScrolls | None:
    h, w = frame.image.shape[:2]
    scale = 1600 / w
    image = cv2.resize(frame.image[:, :, :3], (1600, round(h * scale)), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)
    if image.shape[0] < 810:
        return None
    templates = _templates()
    round_scrolls = _read_round_scrolls(image, scale, templates)
    if round_scrolls is not None:
        return round_scrolls
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    # 独特的 VS 标记定位加载页，同时容纳模拟器标题栏造成的垂直偏移。
    region = gray[625:min(image.shape[0], 890), 689:902]
    scores = scan(region, templates["vs"])
    _, score, _, location = cv2.minMaxLoc(scores)
    if score < 0.75:
        return None
    dx, dy = location[0] + 689 - 729, location[1] + 625 - 695
    if abs(dx) > 24:
        return None

    white = (image.min(axis=2) > 175).astype(np.uint8) * 255
    ranks, icons, centers = [], [], []
    for cx in (33, 303, 573, 1034, 1303, 1578):
        cx += dx
        cy = 553 + dy
        if cy < 24 or cy + 25 > image.shape[0]:
            return None
        icon = _circular_icon(image, cx, cy)
        # 六张卡片都必须有金色圆框，避免误认战斗或结果页。
        hsv = cv2.cvtColor(icon[:, :, :3], cv2.COLOR_BGR2HSV)
        yy, xx = np.mgrid[-24:25, -24:25]
        ring = (xx * xx + yy * yy >= 18**2) & (xx * xx + yy * yy <= 23**2) & (icon[:, :, 3] != 0)
        gold = (hsv[:, :, 0] >= 10) & (hsv[:, :, 0] <= 42) & (hsv[:, :, 1] >= 70) & (hsv[:, :, 2] >= 90)
        if gold[ring].mean() < 0.22:
            return None

        x1, x2 = max(0, cx - 39), min(1600, cx + 40)
        y1, y2 = 613 + dy, 716 + dy
        region = white[y1:y2, x1:x2]
        rank_scores = []
        for rank in (1, 2, 3):
            matches = []
            for suffix in ("", "_right"):
                template = templates[f"rank{rank}{suffix}"]
                if region.shape[0] < template[0] or region.shape[1] < template[1]:
                    return None
                matches.append(float(scan(region, template).max()))
            rank_scores.append(max(matches))
        order = np.argsort(rank_scores)
        if rank_scores[order[-1]] < 0.65 or rank_scores[order[-1]] - rank_scores[order[-2]] < 0.10:
            return None
        ranks.append(int(order[-1]) + 1)
        icons.append(icon)
        centers.append((round(cx / scale), round(cy / scale)))
    if set(ranks[:3]) != {1, 2, 3} or set(ranks[3:]) != {1, 2, 3}:
        return None
    left = tuple(icons[ranks[:3].index(rank)] for rank in (1, 2, 3))
    right = tuple(icons[3 + ranks[3:].index(rank)] for rank in (1, 2, 3))
    return LoadingScrolls(left, right, tuple(ranks), tuple(centers))


class ScrollTracker:
    """检测线程写入、GUI 线程只读；不将截图或对局图标保存到磁盘。"""

    def __init__(self):
        self._lock = threading.Lock()
        self._revision = 0
        self._scrolls = None
        self._last_check = None
        self.loading_visible = False
        self._candidate = None
        self._candidate_since = 0
        self._last_seen = None
        self._captured = False
        self._capture_reason = "first_loading"
        self._entry_candidates = {}
        self._entry_bound = {}

    def _observe_entry(self, frame: Frame) -> bool:
        observations = read_entry_scrolls(frame)
        for side in ("left", "right"):
            observation = observations.get(side)
            if observation is None:
                self._entry_candidates.pop(side, None)
                continue
            bound = self._entry_bound.get(side)
            if bound is not None and same_entry(observation, bound):
                # 同一提示重复出现时保留遮挡更少的版本。
                if observation.occluded_fraction >= bound.occluded_fraction - .05:
                    continue
            candidate = self._entry_candidates.get(side)
            if candidate is None or not same_entry(observation, candidate[0]):
                self._entry_candidates[side] = (observation, frame.timestamp)
                if candidate is None:
                    logger.info("登场秘卷候选 side=%s center=%s masked=%.1f%%", side, observation.center, observation.occluded_fraction*100)
                continue
            if frame.timestamp - candidate[1] < .18:
                continue
            left, right, ranks = ((), (), (None, None)) if self._scrolls is None else self._scrolls.current()
            ranks = list(ranks)
            if side == "left":
                left, ranks[0] = (observation.icon,), None
            else:
                right, ranks[1] = (observation.icon,), None
            with self._lock:
                self._scrolls = LoadingScrolls(left, right, tuple(ranks), (), "entry")
                self._revision += 1
            self._entry_bound[side] = observation
            self._entry_candidates.pop(side, None)
            logger.info("登场秘卷绑定 side=%s center=%s masked=%.1f%% revision=%s", side, observation.center, observation.occluded_fraction*100, self._revision)
        return bool(observations)

    def observe(self, frame: Frame):
        if self._last_check is not None and frame.timestamp - self._last_check < 0.10:
            return
        self._last_check = frame.timestamp
        self.loading_visible = False
        if self._observe_entry(frame):
            self._candidate = None
            return
        observation = read_loading_scrolls(frame)
        # 计时保护只需识别出加载页，不必等待秘卷图标稳定绑定。
        self.loading_visible = observation is not None
        if observation is None:
            self._candidate = None
            if self._last_seen is not None and frame.timestamp - self._last_seen >= 1.0:
                self._captured = False
                self._capture_reason = "loading_after_gameplay"
            return
        # 即使两次加载画面间没有采到黑屏，也根据间隔重新允许绑定。
        if self._last_seen is not None and frame.timestamp - self._last_seen >= 1.0:
            self._captured = False
            self._candidate = None
            self._capture_reason = "loading_after_gap"
        self._last_seen = frame.timestamp
        if self._captured:
            same_layout = observation.layout == self._scrolls.layout
            same_ranks = observation.ranks == self._scrolls.ranks
            if same_layout and same_ranks and _icon_difference(observation, self._scrolls) <= 14:
                return
            self._capture_reason = "layout_changed" if not same_layout else "ranks_changed" if not same_ranks else "icons_changed"
            self._captured = False
            self._candidate = None
        if self._candidate is None or (observation.layout, observation.ranks) != (self._candidate.layout, self._candidate.ranks):
            self._candidate = observation
            self._candidate_since = frame.timestamp
            return
        # 图标外观也必须稳定，防止加载淡入过程中截到黑图或过渡画面。
        difference = _icon_difference(observation, self._candidate)
        if difference > 14:
            self._candidate = observation
            self._candidate_since = frame.timestamp
            return
        if frame.timestamp - self._candidate_since < 0.40:
            return
        with self._lock:
            self._scrolls = observation
            self._revision += 1
        self._captured = True
        # 新开局/换人后，允许相同秘卷的登场条重新校正，不能被上一把缓存拦住。
        self._entry_bound.clear()
        logger.info("加载页秘卷绑定 reason=%s layout=%s ranks=%s current=%s revision=%s", self._capture_reason, observation.layout, observation.ranks,
                    (1, 1) if observation.layout == "team" else observation.ranks, self._revision)

    def snapshot(self):
        with self._lock:
            return self._revision, self._scrolls
