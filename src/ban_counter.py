"""Read x/N as three glyphs, sharing real digit samples between Ban ranks."""
from dataclasses import dataclass

import cv2
import numpy as np
from src.ban_counter_ocr import looks_like_five
from src.features import model, projection, similarity


def segments(image):
    if image.size == 0:
        return []
    hsv = cv2.cvtColor(image[:, :, :3], cv2.COLOR_BGR2HSV)
    mask = ((hsv[:, :, 1] < 90) & (hsv[:, :, 2] > 155)).astype(np.uint8)
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    boxes = sorted((tuple(map(int, row)) for row in stats[1:]
                    if row[3] >= image.shape[0]*.5 and row[4] >= image.shape[0]*.6),
                   key=lambda row: row[0])
    result = []
    for x, y, width, height, _ in boxes:
        glyph = cv2.resize(mask[y:y+height, x:x+width].astype(np.float32)*255, (24, 40))
        # Keep the same confidence threshold while tolerating antialiasing
        # differences caused by a one-pixel window resize.
        glyph = cv2.GaussianBlur(glyph, (0, 0), .9)
        result.append(((x, y, width, height), projection(glyph), glyph))
    return result


@dataclass(frozen=True)
class CounterReading:
    free: int | None = None
    total: int | None = None
    score: float = 0.0


class FractionCounter:
    def __init__(self):
        data = model()
        self.digits = {int(k): list(v) for k,v in data['digits'].items()}
        self.denominators = {int(k): list(v) for k,v in data['denominators'].items()}
        self.slashes = data['slashes']
        self.totals = frozenset((2, 3, 4, 5))

    def _parts(self, image):
        pieces = segments(image)
        candidates = []
        # The narrow glyph "1" changes the centering of the whole sentence,
        # sometimes exposing a stroke of the preceding Chinese character.
        # Locate the verified slash, rather than assuming the first component
        # is always the numerator.
        for index in range(1, len(pieces)-1):
            triple = pieces[index-1:index+2]
            if max(similarity(triple[1][1], slash) for slash in self.slashes) < .88:
                continue
            valid = True
            for (a, *_), (b, *_) in zip(triple, triple[1:]):
                gap = b[0]-(a[0]+a[2])
                if not -.15*a[3] <= gap <= .65*a[3] or not .7 <= a[3]/b[3] <= 1.4:
                    valid = False
            if valid:
                candidates.append(triple)
        return candidates[0] if len(candidates) == 1 else []

    @staticmethod
    def _rank(glyph, references):
        return sorted(((max(similarity(glyph, sample) for sample in samples), value)
                       for value, samples in references.items()), reverse=True)

    def read(self, image, stable=True):
        pieces = self._parts(image)
        if len(pieces) != 3:
            return CounterReading()
        slash_score = max(similarity(pieces[1][1], reference) for reference in self.slashes)
        denominator = self._rank(pieces[2][1], self.denominators)
        numerator = self._rank(pieces[0][1], self.digits)
        # Never store a learned reference from an uncertain frame. Runtime
        # independently requires two matching counts before authorizing input.
        def classify(piece, ranked):
            score, digit = ranked[0]
            known = score >= .88 and score-ranked[1][0] >= .08
            if looks_like_five(piece[2]):
                if known or not stable:
                    return None, 0.
                return 5, .88  # Lower bound for a shape-only match, not a probability.
            return (digit, score) if known else (None, score)

        total, dscore = classify(pieces[2], denominator)
        free, nscore = classify(pieces[0], numerator)
        score = min(slash_score, nscore, dscore)
        if total is None or free is None or free > total:
            return CounterReading(score=score)
        return CounterReading(free, total, score)
