"""从忍者登场时查克拉条下方的秘卷提示条截取图标，无须读取忍者名。"""
from dataclasses import dataclass

import cv2
import numpy as np

from src.capture import Frame


@dataclass(frozen=True)
class EntryScroll:
    icon: np.ndarray
    center: tuple[int, int]
    occluded_fraction: float = 0.0


def same_entry(first: EntryScroll, second: EntryScroll) -> bool:
    """允许圆心两像素抖动，只比较双方未被遮挡的圆内图案。"""
    a, b = first.icon, second.icon
    yy, xx = np.mgrid[:69, :69]
    core = (xx-34)**2 + (yy-34)**2 <= 25**2
    best = float("inf")
    for dx in (-2, 0, 2):
        for dy in (-2, 0, 2):
            shifted = cv2.warpAffine(b, np.float32([[1, 0, dx], [0, 1, dy]]), (69, 69))
            valid = core & (a[:, :, 3] > 200) & (shifted[:, :, 3] > 200)
            if int(valid.sum()) < 900:
                continue
            best = min(best, float(np.abs(a[:, :, :3].astype(np.int16)-shifted[:, :, :3].astype(np.int16))[valid].mean()))
    return best <= 20


def _banner_text(image, cx, cy, side):
    x1, x2 = (cx + 33, cx + 207) if side == "left" else (cx - 207, cx - 33)
    tile = image[cy-17:cy+18, x1:x2]
    if tile.shape[:2] != (35, 174):
        return False
    hsv = cv2.cvtColor(tile, cv2.COLOR_BGR2HSV)
    white = ((hsv[:, :, 1] < 110) & (hsv[:, :, 2] > 170)).astype(np.uint8)
    if not .025 < float(white.mean()) < .40:
        return False
    if float((cv2.cvtColor(tile, cv2.COLOR_BGR2GRAY) < 100).mean()) < .32:
        return False
    _, _, stats, _ = cv2.connectedComponentsWithStats(white, 8)
    glyphs = [(x, w) for x, y, w, h, area in stats[1:] if 3 <= w <= 30 and 8 <= h <= 30 and area >= 15]
    return len(glyphs) >= 3 and max(x+w for x, w in glyphs) - min(x for x, w in glyphs) >= 48


def _summon_circle(image, normalized_height):
    # 通灵按钮默认位于右侧；实际拟合圆框，避免假定正好挡住固定的一个角。
    expected_y = round(normalized_height * .255)
    x1, y1 = 1365, max(0, expected_y - 80)
    roi = image[y1:expected_y+80, x1:1535]
    circles = cv2.HoughCircles(cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY), cv2.HOUGH_GRADIENT,
                               1, 50, param1=110, param2=24, minRadius=48, maxRadius=75)
    if circles is not None:
        candidates = [(float(x+x1), float(y+y1), float(r)) for x, y, r in circles[0]
                      if abs(x+x1-1440) <= 25 and abs(y+y1-expected_y) <= 25]
        if candidates:
            return min(candidates, key=lambda circle: abs(circle[0]-1440)+abs(circle[1]-expected_y))
    # 圆框本身看不清时保守排除默认通灵按钮范围，不把头像拼到秘卷上。
    return 1440, expected_y, 70


def read_entry_scrolls(frame: Frame) -> dict[str, EntryScroll]:
    height, width = frame.image.shape[:2]
    scale = 1600 / width
    normalized_height = round(height * scale)
    if not 810 <= normalized_height <= 1050:
        return {}
    # 只缩放顶部，登场提示不依赖中央的大字、VS 标记或左右同时可见。
    strip_h = min(height, round(height * .36))
    image = cv2.resize(frame.image[:strip_h, :, :3], (1600, round(strip_h * scale)))
    expected_y = round(normalized_height * .195)
    observations = {}
    for side, expected_x in (("left", 211), ("right", 1387)):
        x1, y1 = expected_x-55, expected_y-54
        roi = image[y1:expected_y+55, x1:expected_x+56]
        circles = cv2.HoughCircles(cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY), cv2.HOUGH_GRADIENT,
                                   1, 25, param1=90, param2=18, minRadius=25, maxRadius=37)
        if circles is None:
            continue
        candidates = sorted(circles[0], key=lambda circle: abs(circle[0]+x1-expected_x)+abs(circle[1]+y1-expected_y))
        for x, y, radius in candidates:
            cx, cy = round(float(x)+x1), round(float(y)+y1)
            if abs(cx-expected_x) > 20 or abs(cy-expected_y) > 22 or not _banner_text(image, cx, cy, side):
                continue
            # 固定输出尺寸，避免 Hough 半径的微小抖动破坏连续确认。
            icon = np.zeros((69, 69, 4), dtype=np.uint8)
            tile = image[cy-34:cy+35, cx-34:cx+35]
            if tile.shape[:2] != (69, 69):
                continue
            icon[:, :, :3] = tile
            alpha = np.zeros((69, 69), dtype=np.uint8)
            cv2.circle(alpha, (34, 34), 34, 255, -1, cv2.LINE_AA)
            icon[:, :, 3] = alpha
            before = int((icon[:, :, 3] != 0).sum())
            if side == "right":
                sx, sy, sr = _summon_circle(image, normalized_height)
                yy, xx = np.mgrid[cy-34:cy+35, cx-34:cx+35]
                icon[(xx-sx)**2 + (yy-sy)**2 <= (sr+5)**2, 3] = 0
            remaining = int((icon[:, :, 3] != 0).sum())
            occlusion = 1 - remaining / before
            if occlusion > .45:
                continue
            observations[side] = EntryScroll(icon, (round(cx/scale), round(cy/scale)), occlusion)
            break
    return observations
