"""Ban 红圈与本局顶部参照；只读图像，不发送游戏输入。"""
import cv2
import numpy as np


def marker_masks(image):
    hsv = cv2.cvtColor(cv2.resize(image, (64, 64)), cv2.COLOR_BGR2HSV)
    red = (((hsv[:, :, 0] < 12) | (hsv[:, :, 0] > 170)) &
           (hsv[:, :, 1] > 130) & (hsv[:, :, 2] > 100)).astype(np.float32)
    white = ((hsv[:, :, 1] < 80) & (hsv[:, :, 2] > 165)).astype(np.float32)
    return red, white


class SelectionMarker:
    """同一位置必须同时匹配红色环体与白色描边，红发/红色皮肤不能冒充。"""

    def __init__(self, reference):
        red, white = marker_masks(reference)
        _, labels, stats, _ = cv2.connectedComponentsWithStats(red.astype(np.uint8))
        if len(stats) < 2:
            raise ValueError("红圈校准样本没有红色环体")
        component = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        red = (labels == component).astype(np.float32)
        white *= cv2.dilate(red, np.ones((5, 5), np.uint8))
        self.red = cv2.erode(red, np.ones((3, 3), np.uint8))
        self.white = white
        self.red_count, self.white_count = float(self.red.sum()), float(white.sum())
        if not 400 <= self.red_count <= 2800 or self.white_count < 80:
            raise ValueError("红圈校准必须包含完整头像及白色描边")

    def match(self, image, known_portrait=False):
        red, white = marker_masks(image)
        kernel = np.ones((3, 3), np.uint8)
        red = cv2.dilate(red, kernel)
        white = cv2.dilate(white, kernel)
        # 允许图标边框和红圈动画带来的小幅偏移；两种颜色必须取同一偏移。
        red_scores = cv2.matchTemplate(cv2.copyMakeBorder(red, 4, 4, 4, 4, cv2.BORDER_CONSTANT),
                                       self.red, cv2.TM_CCORR) / self.red_count
        white_scores = cv2.matchTemplate(cv2.copyMakeBorder(white, 4, 4, 4, 4, cv2.BORDER_CONSTANT),
                                         self.white, cv2.TM_CCORR) / self.white_count
        score = np.minimum(red_scores/.82, white_scores/.65)
        position = np.unravel_index(np.argmax(score), score.shape)
        red_support, white_support = float(red_scores[position]), float(white_scores[position])
        if red_support >= .82 and white_support >= .65:
            return True
        if red_support < .35 or white_support < .22:
            return False
        # 相似红色头像还需有独立的头像身份匹配证据，不能仅因环体不足就判未选。
        if known_portrait and red_support < .65 and white_support < .60:
            return False
        return None


class TopAnchors:
    """每局学习八个头像内部参照，返回时比较整行；不固定上一局某个忍者。"""

    def __init__(self):
        self.outside_seen = False
        self.entered_at = None
        self.can_seed = False
        self.anchors = None
        self.extra_anchors = []
        self.keys = []
        self.votes = 0

    def outside(self):
        self.outside_seen = True
        self.entered_at = None
        self.can_seed = False
        self.anchors = None
        self.extra_anchors = []
        self.keys = []
        self.votes = 0

    def enter(self, timestamp):
        if self.entered_at is None:
            self.entered_at = timestamp
            self.can_seed = self.outside_seen
            self.outside_seen = False

    @staticmethod
    def face(image):
        height, width = image.shape[:2]
        x, y = round(width*.4), round(height*.32)
        return image[y:y+round(height*.36), x:x+round(width*.25)]

    @classmethod
    def patch(cls, image):
        return cv2.resize(cls.face(image), (24, 32))

    def observe(self, images, identities, selected, free_slots, total, timestamp, stable, score_patch):
        self.votes = 0
        if len(images) < 8:
            return False
        patches = [self.patch(image) for image in images[:8]]
        if self.anchors is None:
            old_count = total-free_slots if free_slots is not None else -1
            if (not self.can_seed or not stable or timestamp-self.entered_at > 4 or
                    not 0 <= old_count <= total or
                    any(value is not True for value in selected[:old_count]) or
                    any(value is not False for value in selected[old_count:8]) or
                    sum(float(patch.std()) >= 8 for patch in patches) < 6):
                return False
            self.anchors = patches
            self.extra_anchors = [self.patch(image) for image in images[8:16]]
            self.keys = [identities[index] or f"previous-{index}" for index in range(old_count)]
        self.votes = sum(float(reference.std()) >= 8 and score_patch(patch, reference) >= .86
                         for patch, reference in zip(patches, self.anchors))
        if self.votes >= 6:
            return True
        # 取消三个以上旧 Ban 后，红圈消失会同时改变多个头像。
        # 仅在剩余红圈与名额一致时，借助后八张未操作的头像复核顶部。
        if (not stable or self.votes < 3 or len(self.extra_anchors) != 8 or
                len(images) < 16 or free_slots is None or not 0 < total-free_slots <= len(self.keys) or
                any(value is None for value in selected[:16]) or
                sum(selected[:len(self.keys)]) != total-free_slots or
                any(selected[len(self.keys):16])):
            return False
        extra_votes = sum(float(ref.std()) >= 8 and score_patch(self.patch(image), ref) >= .86
                          for image, ref in zip(images[8:16], self.extra_anchors))
        return extra_votes >= 6
