"""决斗场豆槽：限定左右坐标与两档高度，锁定后在原位置采样。"""

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from src.capture import Frame
from src.config import ChakraSlot

NORMAL_WIDTH = 1600
ACQUIRE_SCORE = 0.65
TRACK_SCORE = 0.40
LOCK_SECONDS = 0.15
RELOCATE_SECONDS = 0.50


@dataclass(frozen=True)
class BeanObservation:
    count: int | None
    centers: tuple[tuple[int, int], ...] = ()
    confidence: float = 0.0
    palette: str = "unknown"
    relocated: bool = False


@dataclass(frozen=True)
class NormalizedFrame:
    strip: np.ndarray
    height: int
    scale: float


def normalize_frame(frame: Frame) -> NormalizedFrame:
    h, w = frame.image.shape[:2]
    scale = NORMAL_WIDTH / w
    strip_h = max(1, min(h, int(h * 0.22)))
    strip = cv2.resize(
        frame.image[:strip_h, :, :3],
        (NORMAL_WIDTH, max(1, round(strip_h * scale))),
        interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR,
    )
    return NormalizedFrame(strip, round(h * scale), scale)


@lru_cache(maxsize=1)
def _templates() -> dict[str, tuple[np.ndarray, ...]]:
    from src.features import model, diamond
    return {key: tuple(diamond((31,21), row) for row in values)
            for key,values in model()["large"].items()}


@lru_cache(maxsize=1)
def _foreground_templates():
    yy, xx = np.mgrid[-15:16, -10:11]
    # 只比较菱形和边缘，排除随战斗变化的矩形四角背景。
    mask = (abs(xx) / 9 + abs(yy) / 14 <= 1.15).astype(np.uint8)
    vectors = {}
    for key, templates in _templates().items():
        rows = np.stack([tile[mask != 0].astype(np.float32) for tile in templates])
        rows -= rows.mean(axis=1, keepdims=True)
        rows /= np.maximum(np.linalg.norm(rows, axis=1, keepdims=True), 1e-6)
        vectors[key] = rows
    return mask, vectors


def _shape_score(tile, key):
    mask, vectors = _foreground_templates()
    values = tile[mask != 0].astype(np.float32)
    values -= values.mean()
    norm = float(np.linalg.norm(values))
    if norm < 1e-6:
        return 0.0
    return float(np.clip((vectors[key] @ (values / norm)).max(), -1, 1))


class AdaptiveBeanDetector:
    def __init__(self, side: str, slot: ChakraSlot, y_offset_px: int = 20, threshold: int = 128, sample_radius: int = 2):
        self.side = side
        self.slot = slot
        self.y_offset_px = y_offset_px
        self.threshold = threshold
        self.sample_radius = sample_radius
        self.reset_location()

    def reset_location(self):
        self._pose = None
        self._bank = None
        self._published_bank = None
        self._candidate_pose = None
        self._candidate_bank = None
        self._candidate_since = 0.0
        self._missing_since = None

    def _read_pose(self, frame, normalized, pose):
        x, y, step = pose
        scale = normalized.scale
        centers = tuple((round((x + index * step) / scale), round(y / scale)) for index in range(4))
        features, tiles = [], []
        for index, (px, py) in enumerate(centers):
            sx = x + index * step
            tile = normalized.strip[y - 15:y + 16, sx - 10:sx + 11]
            radius = self.sample_radius
            patch = frame.image[max(0, py - radius):py + radius + 1, max(0, px - radius):px + radius + 1, :3]
            if tile.shape[:2] != (31, 21) or patch.shape[:2] != (2 * radius + 1, 2 * radius + 1):
                return BeanObservation(None, centers)
            hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
            hue, saturation, value = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
            gray = float(cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY).mean())
            white = float(((saturation <= 85) & (value >= 180)).mean())
            colors = {
                "blue": float(((hue >= 80) & (hue <= 125) & (saturation >= 30)).mean()),
                "purple": float(((hue >= 125) & (hue <= 170) & (saturation >= 30)).mean()),
                "gold": float(((hue >= 10) & (hue <= 40) & (saturation >= 40)).mean()),
            }
            features.append((gray, float(value.mean()), white, colors))
            tiles.append(cv2.cvtColor(tile, cv2.COLOR_BGR2HSV)[:, :, 2])

        best = BeanObservation(None, centers)
        for palette in ("blue", "purple", "gold"):
            occupancy, scores = [], []
            for tile, (gray, value, white, colors) in zip(tiles, features):
                # 蓝白/金色继续使用第一阶段灰度阈值；紫色另看最大通道亮度。
                full = gray > self.threshold or (palette == "purple" and value > 160)
                if full:
                    if colors[palette] < 0.60 and not (palette != "gold" and white >= 0.60):
                        break
                elif palette == "gold" or colors[palette] < 0.60 or value > 125 or value < 20:
                    break
                key = palette + ("_full" if full else "_empty")
                score = _shape_score(tile, key)
                if score < (ACQUIRE_SCORE if palette == "gold" else TRACK_SCORE):
                    break
                occupancy.append(full)
                scores.append(score)
            if len(occupancy) != 4:
                continue
            count = sum(occupancy)
            expected = [index < count if self.side == "left" else index >= 4 - count for index in range(4)]
            if occupancy != expected or (palette == "gold" and count != 4):
                continue
            confidence = 0.7 * min(scores) + 0.3 * float(np.mean(scores))
            if confidence > best.confidence:
                best = BeanObservation(count, centers, confidence, palette)
        return best

    def _search(self, normalized, allowed_bank=None):
        strip, h, scale = normalized.strip, normalized.height, normalized.scale
        base_x = round(NORMAL_WIDTH * self.slot.x_ratio)
        base_y = round(h * self.slot.y_ratio)
        spacing = max(10, round(NORMAL_WIDTH * self.slot.spacing))
        banks = {0: list(range(base_y - 3, base_y + 4))}
        # 20px 保留旧配置含义；另一候选兼容参考图片本身的缩放。
        offsets = {round(self.y_offset_px * scale), round(self.y_offset_px * 1600 / 1869)}
        banks[1] = sorted({base_y + offset + dy for offset in offsets for dy in range(-3, 4)})
        if allowed_bank is not None:
            banks = {allowed_bank: banks[allowed_bank]}
        ys = sorted({y for rows in banks.values() for y in rows if 15 <= y < strip.shape[0] - 15})
        # 容许角色 HUD 的小幅横移，但不允许整颗豆距的错位。
        x_tolerance = min(12, spacing // 2 - 1)
        x_min, x_max = max(10, base_x - x_tolerance), min(1600 - 11 - 3 * (spacing + 1), base_x + x_tolerance)
        if not ys or x_min > x_max:
            return None
        roi_y, roi_x = min(ys) - 15, x_min - 10
        roi = strip[roi_y:max(ys) + 16, roi_x:x_max + 3 * (spacing + 1) + 11]
        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        value, hue, saturation = hsv[:, :, 2], hsv[:, :, 0], hsv[:, :, 1]
        core_value = cv2.medianBlur(value, 5)
        white = (saturation <= 85) & (value >= 180)
        mask, _ = _foreground_templates()
        maps = {}
        for key, templates in _templates().items():
            palette, state = key.split("_")
            low, high = {"blue": (80, 125), "purple": (125, 170), "gold": (10, 40)}[palette]
            colored = (hue >= low) & (hue <= high) & (saturation >= 30)
            color = colored | white if state == "full" and palette != "gold" else colored
            fraction = cv2.boxFilter(color.astype(np.float32), -1, (5, 5))
            gate = (fraction >= .60) & ((core_value >= 160) if state == "full" else ((core_value >= 20) & (core_value <= 125)))
            score = np.full(value.shape, -1, dtype=np.float32)
            interior = score[15:-15, 10:-10]
            for template in templates:
                matched = cv2.matchTemplate(value, template, cv2.TM_CCOEFF_NORMED, mask=mask)
                matched = np.nan_to_num(matched, nan=-1, posinf=-1, neginf=-1)
                np.maximum(interior, np.clip(matched, -1, 1), out=interior)
            score[~gate] = -1
            maps[key] = score

        best = None
        width = x_max - x_min + 1
        for bank, rows in banks.items():
            indices = np.array([y - roi_y for y in rows if y in ys])
            if not indices.size:
                continue
            for step in range(spacing - 1, spacing + 2):
                for palette in ("blue", "purple", "gold"):
                    for count in range(5):
                        if palette == "gold" and count != 4:
                            continue
                        slots = []
                        for index in range(4):
                            full = index < count if self.side == "left" else index >= 4 - count
                            key = palette + ("_full" if full else "_empty")
                            slots.append(maps[key][indices, 10 + index * step:10 + index * step + width])
                        stack = np.stack(slots)
                        minimum = stack.min(axis=0)
                        quality = .7 * minimum + .3 * stack.mean(axis=0)
                        quality[minimum < (.71 if palette == "purple" else ACQUIRE_SCORE)] = -1
                        row, col = np.unravel_index(int(quality.argmax()), quality.shape)
                        confidence = float(quality[row, col])
                        if confidence >= ACQUIRE_SCORE and (best is None or confidence > best[0]):
                            best = confidence, (x_min + int(col), int(indices[row]) + roi_y, step), bank
        return best

    def observe(self, frame: Frame, normalized: NormalizedFrame | None = None) -> BeanObservation:
        normalized = normalize_frame(frame) if normalized is None else normalized
        if self._pose is not None:
            observation = self._read_pose(frame, normalized, self._pose)
            if observation.count is not None:
                self._missing_since = None
                self._candidate_bank = None
                return observation
            if self._missing_since is None:
                self._missing_since = frame.timestamp
            if frame.timestamp - self._missing_since < RELOCATE_SECONDS:
                return observation

        # 持续丢失后才重新获取；仍只允许标定附近的两档高度。
        found = self._search(normalized)
        if found is None:
            self._candidate_bank = None
            return BeanObservation(None)
        _, pose, bank = found
        observation = self._read_pose(frame, normalized, pose)
        if observation.count is None:
            self._candidate_bank = None
            return observation
        same_candidate = self._candidate_bank == bank and self._candidate_pose is not None and all(abs(a - b) <= 2 for a, b in zip(pose, self._candidate_pose))
        if not same_candidate:
            self._candidate_bank, self._candidate_pose = bank, pose
            self._candidate_since = frame.timestamp
        ready = frame.timestamp - self._candidate_since >= LOCK_SECONDS
        if self._pose is not None and not ready:
            return BeanObservation(None)
        relocated = self._published_bank is not None and (
            bank != self._published_bank
            or (self._pose is not None and any(abs(a - b) > 2 for a, b in zip(pose, self._pose)))
        )
        self._published_bank = bank
        if ready:
            self._pose, self._bank = pose, bank
            self._missing_since = None
        return BeanObservation(observation.count, observation.centers, observation.confidence, observation.palette, relocated)
