"""定位决斗场两侧的变色、六槽及下移豆条。统一从头像向内读取。"""
from dataclasses import replace
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from src.vision import BeanObservation


@lru_cache(maxsize=1)
def _shapes():
    from src.features import model, diamond
    return {key: diamond((21,15), values) for key,values in model()["small"].items()}


def _match_row(strip, step):
    # 在 1391 宽的标定坐标中搜索。位置由整行菱形共同确定，不能只看中心亮度。
    hsv = cv2.cvtColor(strip, cv2.COLOR_BGR2HSV)
    h, s, v = cv2.split(hsv)
    blue = (h >= 78) & (h <= 124)
    violet = (h >= 125) & (h <= 169)
    warm = (h <= 40) | (h >= 174)
    white = (v >= 196) & (s < 85)
    def support(mask):
        return cv2.boxFilter(mask.astype(np.float32), -1, (7, 7))

    # x,y 为靠头像的第一颗豆的候选中心；末两维是纵向、横向搜索偏移。
    x = 53 + np.arange(-11, 12)[None, :] + np.rint(step*np.arange(6))[:, None].astype(int)
    y = np.arange(29, 64)
    def slots(field):
        return field[y[:, None], x[:, None, :]]

    value = slots(cv2.blur(v, (5, 5)))
    cold = slots(support(blue & (s >= 35)))
    purple = slots(support(violet & (s >= 40)))
    light = slots(support(white))
    orange = slots(support(warm & (s >= 65) & (v >= 150)))
    red = slots(support(((h <= 12) | (h >= 174)) & (v >= 145) & (s >= 110)))
    empty = (cold > .65) & (value >= 28) & (value < 123)
    full = (cold + light > .68) & (value >= 165)
    dark = (purple > .62) & (value >= 25) & (value < 119)
    bright = (purple + light > .65) & (value > 152)
    hot = (orange + light > .64) & (value > 155)
    candidates = []
    for name, filled, blank in (("blue", full, empty), ("purple", bright, dark)):
        valid = (filled[:4] | blank[:4]).all(0) & ~(blank[:3] & filled[1:4]).any(0)
        color = cold if name == "blue" else purple
        valid &= (color[:4] > .35).sum(0) >= 2
        if valid.any():
            candidates.append((name, valid, filled[:4].sum(0)))
    if hot[:4].all(0).any():
        six = (red[:3] > .5).sum(0) >= 2
        tail = (hot[4:] | empty[4:]).all(0) & ~(empty[4] & hot[5])
        candidates.append(("red", hot[:4].all(0) & six & tail, hot.sum(0)))
        candidates.append(("gold", hot[:4].all(0) & ~six & (red[:4].mean(0) < .35),
                           hot[:4].sum(0)))
    best = None
    for name, valid, counts in candidates:
        if not valid.any():
            continue
        def match(key):
            scores = cv2.matchTemplate(v, _shapes()[key], cv2.TM_CCOEFF_NORMED)
            return slots(cv2.copyMakeBorder(scores, 10, 10, 7, 7, cv2.BORDER_CONSTANT))
        quality = match(name)
        if name == "blue":
            quality = np.where(full, quality, match("empty"))
        elif name == "purple":
            quality = np.where(bright, np.maximum(quality, match("violet")), match("dark"))
        # 发光连线可能遮住一部分菱形，仍需多颗轮廓吻合。
        scores = quality[:4]
        confidence = np.where(valid, scores.mean(0), -1)
        iy, ix = np.unravel_index(confidence.argmax(), confidence.shape)
        score = float(confidence[iy, ix])
        if score < (.67 if name == "red" else .47) or (scores[:, iy, ix] > .48).sum() < 2:
            continue
        count = int(counts[iy, ix])
        # 紫豆获得时的亮光会扫过旁边空槽，末颗已亮豆也必须有菱形轮廓。
        if name == "purple" and 0 < count < 4 and scores[count-1, iy, ix] < .30:
            continue
        size = 4
        if name == "red" or (name == "blue" and empty[4:, iy, ix].all()
                              and quality[4:, iy, ix].min() > .38):
            size = 6
        if best is None or score > best[0]:
            best = score, name, count, x[:size, ix], int(y[iy])
    return best


def read_row(frame, slot, side):
    h, w = frame.image.shape[:2]
    scale = w / 1391
    step = slot.spacing * 1391
    if not 20 <= step <= 24 or w < 480:
        return None
    right = side == "right"
    origin = round(w * (slot.x_ratio + (3 * slot.spacing if right else 0)))
    start = round(origin - (147 if right else 53)*scale)
    top = round(h * slot.y_ratio - 35*scale)
    if start < 0 or top < 0:
        return None
    area = frame.image[top:top+round(85*scale), start:start+round(200*scale), :3]
    if area.shape[:2] != (round(85*scale), round(200*scale)):
        return None
    strip = cv2.resize(area, (200, 85))
    if right:
        strip = cv2.flip(strip, 1)
    result = _match_row(strip, step)
    if result is None:
        return None
    score, name, count, xs, y = result
    centers = tuple((start+round((199-int(x) if right else int(x))*scale),
                     top+round(y*scale)) for x in xs)
    return BeanObservation(count, centers, score, name)


class RowTracker:
    """锁定特殊豆条后，遮挡期间不回退到四个固定采样点。"""
    def __init__(self, side, slot):
        self.side, self.slot = side, slot
        self.reset()

    def reset(self):
        self.special = False
        self.lower = None
        self.last_seen = None
        self.last_six = None

    def observe(self, frame):
        row = read_row(frame, self.slot, self.side)
        # 六槽满四豆必为红色。升豆闪光中，下方特效可能短暂匹配普通满槽。
        if row is not None and len(row.centers) == 6:
            self.last_six = frame.timestamp
        elif (row is not None and row.count == 4 and self.last_six is not None
              and frame.timestamp - self.last_six < .5):
            return BeanObservation(None)
        if row is None:
            if self.special or (self.last_seen is not None and frame.timestamp-self.last_seen <= 1):
                return BeanObservation(None)
            return None
        self.last_seen = frame.timestamp
        height, width = frame.image.shape[:2]
        lower = row.centers[0][1] - self.slot.y_ratio * height > width * .007
        special = lower or row.palette == "purple" or len(row.centers) == 6
        moved = self.lower is not None and lower != self.lower
        self.lower = lower
        # 变色时保持同一条基线，换高度时重新确认。
        self.special = special
        return replace(row, relocated=moved)
