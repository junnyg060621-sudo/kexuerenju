"""Battle portraits anchor the resource row independently on each side."""
from dataclasses import dataclass
import logging
import cv2
import numpy as np

from src.features import scan
from src.chakra import read_row
from src.substitution_audio import references
from src.vision import BeanObservation

logger = logging.getLogger(__name__)


def sage_scroll(icon):
    """Compare the visible core of the entry badge, ignoring the summon overlay."""
    patch = cv2.resize(icon, (48, 48))
    y, x = np.ogrid[-24:24, -24:24]
    mask = x*x + y*y < 18**2
    if patch.shape[2] == 4:
        mask &= patch[:, :, 3] > 128
    if mask.sum() < 550:
        return False
    gray = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)
    padded = cv2.copyMakeBorder(gray, 4, 4, 4, 4, cv2.BORDER_REPLICATE)
    return float(scan(padded, references()["sage"]).max()) > .77


@dataclass(frozen=True)
class Reading:
    name: str
    row: BeanObservation
    full: bool
    refill: bool
    dimmed: bool = False
    drained: bool = False
    gold: bool = False


def read_hud(image, right, *, frame=None, detector=None):
    h, w = image.shape[:2]
    if w < 320 or h < w * .12:
        return None
    scale = w / 1036
    width = round(155 * scale)
    crop = image[:round(105*scale), :, :3]
    area = cv2.resize(crop[:, -width:] if right else crop[:, :width], (155, 105))
    gray = cv2.cvtColor(area, cv2.COLOR_BGR2GRAY)
    best = .88
    found = None
    for name in ("sasuke", "mei"):
        ref = references()[name]
        _, score, _, loc = cv2.minMaxLoc(scan(gray, ref))
        if score > best:
            found = (name, loc[0]+20+(881 if right else 0), loc[1]+25)
            best = score
    if not found:
        return None
    name, cx, cy = found
    local_x = cx - (881 if right else 0)
    # The training menu dims the HUD but leaves portrait correlation almost unchanged.
    if area[cy+6:cy+21, local_x-10:local_x+10].mean() < 135:
        return Reading(name, BeanObservation(None), False, False, True)
    sign = -1 if right else 1
    training = abs(cx - (945 if right else 56)) < 5
    located = None
    if not training and frame is not None:
        located = read_row(frame, detector.slot, detector.side)
        if located is not None and len(located.centers) != 4:
            located = None
        # Purple combat flashes can resemble four beans below Sasuke's real row.
        if name == "sasuke" and located is not None and (
                located.palette == "purple" or abs(located.centers[0][1]/scale - cy - 19) > 5):
            located = None
    # Mei's thin meter fits above the normal row. Never fall back to the arena
    # below the diamonds when the row matcher loses them in a flash.
    y = round((cy + 19)*scale)
    xs = [round((cx+sign*(44+i*16.5))*scale) for i in range(4)]
    rad = max(1, round(3*scale))
    values = np.array([image[y-rad:y+rad+1, x-rad:x+rad+1, :3].mean((0,1)) for x in xs])
    bright = values.max(axis=1)
    lit = bright > 170
    count = int(lit.sum())
    if np.any(lit[count:]) or np.any((bright > 136) & (bright < 170)):
        count = None
    if not located and np.any(values.min(axis=1) > 205):
        # A white particle can cover an empty slot for the entire debounce period.
        count = None
    full = drained = gold = False
    if name == "mei":
        # A near-full bar is already green. Only the charged bar glows.
        lo, hi = sorted(round((cx+sign*d)*scale) for d in (105, 190))
        top = cy + 6
        bottom = cy + 12
        bar = image[round(top*scale):round(bottom*scale), lo:hi, 1]
        full = bool((bar.max(axis=0) > 220).mean() > .75)
        drained = bool((bar.max(axis=0) < 115).mean() > .80)
        gold = bool(((values[:,2] > 195) & (values[:,1] > 110) & (values[:,0] < 185)).all())
    # Training reset flashes the entire resource row white, unlike a gold refill.
    refill = training and values.min() > 215
    row = located or BeanObservation(count, tuple((x,y) for x in xs), best, name)
    return Reading(name, row, full, refill, drained=drained, gold=gold)


class Fighter:
    def __init__(self, state):
        self.state = state
        self.name = self.candidate = None
        self.hits = self.charged_frames = 0
        self.last_seen = self.last_full = self.last_drop = -float("inf")
        self.charged_at = float("inf")
        self.refilling = False
        self.charged_count = None
        self.count_seen = -float("inf")
        self.drain_start = None

    def switch(self, name):
        self.state.clear()
        self.__init__(self.state)
        self.name = name

    def energy(self, reading, now, reduced=False):
        if reading.full:
            self.drain_start = None
            self.charged_frames += 1
            if self.charged_frames >= 2:
                self.charged_at = min(self.charged_at, now)
                self.last_full = now
                # Active substitution is available even with zero beans.
                self.state.set_ready(True)
                if reading.row.count is not None:
                    self.charged_count = reading.row.count
                    self.count_seen = now
        else:
            self.charged_frames = 0
            # Active substitution drains only the meter. A bean drop is handled
            # separately by BattleRules.drop after it passes the normal debounce.
            if (reading.drained and self.charged_count is not None
                    and reading.row.count == self.charged_count
                    and (reading.row.count != 4 or reading.gold)
                    and now - self.count_seen <= .42
                    and self.last_full - self.charged_at >= .10):
                if self.drain_start is None:
                    self.drain_start = now
                elif now - self.drain_start >= .15:
                    self.state.trigger(self.drain_start, special=True, reduced=reduced)
                    logger.info("照美冥主动替身，能量清空，豆数保持 %s", self.charged_count)
                    self.consume_charge()
            else:
                self.drain_start = None
            if now - self.last_full > .45:
                self.state.set_ready(False)
                self.consume_charge()

    def consume_charge(self):
        self.charged_at = float("inf")
        self.last_full = self.count_seen = -float("inf")
        self.charged_count = self.drain_start = None
        self.charged_frames = 0


class BattleRules:
    """One owner (detector thread) for both sides and shared audio arbitration."""
    def __init__(self, left, right, audio):
        self.sides = {"left": Fighter(left), "right": Fighter(right)}
        self.pending = []
        self.audio = audio
        self.dimmed_at = None
        self.scroll_revision = None
        self.reduced = set()

    def scrolls(self, tracker):
        revision, current = tracker.snapshot()
        if revision == self.scroll_revision:
            return
        self.scroll_revision = revision
        self.reduced.clear()
        if current is not None:
            for side, icons in zip(self.sides, current.current()[:2]):
                if icons and sage_scroll(icons[0]):
                    self.reduced.add(side)
        logger.info("仙人模式秘卷 revision=%s sides=%s", revision, sorted(self.reduced))

    def clear(self):
        self.pending.clear()
        for fighter in self.sides.values():
            fighter.switch(None)

    def observe(self, frame, detector):
        side, now = detector.side, frame.timestamp
        f = self.sides[side]
        reading = read_hud(frame.image, side == "right", frame=frame, detector=detector)
        name = reading.name if reading else None
        if name != f.candidate:
            f.candidate, f.hits = name, 0
        f.hits += 1
        if name != f.name:
            # Do not carry a cooldown across fighters or switch on a one-frame flash.
            if f.hits < 2 or (not name and now - f.last_seen < 1.0):
                return BeanObservation(None)
            f.switch(name)
            self.pending = [p for p in self.pending if p[0] != side]
            detector.reset()
        if reading:
            f.last_seen = now
            if reading.dimmed:
                self.dimmed_at = now
                return BeanObservation(None)
            if reading.refill and not f.refilling:
                f.switch(name)
                f.last_seen = now
                self.pending = [p for p in self.pending if p[0] != side]
                detector.reset()
            f.refilling = reading.refill
            if name == "sasuke":
                self.audio.enable()
            else:
                f.energy(reading, now, side in self.reduced)
            return reading.row
        return None

    def drop(self, side, at, spent):
        f = self.sides[side]
        if spent >= 4:
            if f.name == "mei":
                f.consume_charge()
                f.state.set_ready(False)
            logger.info("[%s] 忽略奥义多豆消耗 spent=%d", side, spent)
            return False
        f.last_drop = at
        # Even a regular fighter's drop can make an output sound ambiguous.
        for event in self.pending:
            if abs(event[1] - at) <= .32:
                event[2] = True
        if f.name == "sasuke":
            ambiguous = any(other is not f and abs(other.last_drop-at) <= .32
                            for other in self.sides.values())
            accepted = f.state.trigger(at, beans_spent=spent, estimated=True, reduced=side in self.reduced)
            if accepted or f.state.display()[1]:
                self.pending.append([side, at, ambiguous])
            return accepted
        special = (f.name == "mei" and spent == 1 and f.charged_at <= at and
                   at - f.last_full <= .35 and f.charged_frames == 0)
        if special:
            f.consume_charge()
        return f.state.trigger(at, beans_spent=spent, special=special, reduced=side in self.reduced)

    def resolve(self, now):
        while self.pending and now - self.pending[0][1] >= 1.0:
            side, at, ambiguous = self.pending.pop(0)
            score = 0. if ambiguous else self.audio.score(at)
            confirmed = score >= .105 and self.sides[side].state.confirm(at)
            logger.info("[%s] 替身音效 score=%.3f ambiguous=%s confirmed=%s", side, score, ambiguous, confirmed)
