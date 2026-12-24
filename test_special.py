import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from src.detector import TargetState
from src.special_hud import BattleRules, read_hud
from src.substitution_audio import OutputAudio, audio_kernel, sound_score


def references():
    # Synthetic fixtures for the voting classifier, independent of game assets.
    rng = np.random.default_rng(17)
    return {name: rng.choice(np.array([60, 255], np.uint8), (h,w,1)).repeat(3,2)
            for name,h,w in (("sasuke",50,40), ("mei",50,40), ("sage",48,48))}


def hud(name, right=False, full=False):
    image = np.zeros((582, 1036, 4), np.uint8)
    cx = 965 if right else 71
    image[25:75, cx-20:cx+20, :3] = references()[name]
    y = 69
    for i in range(3):
        x = round(cx + (-1 if right else 1)*(44+i*16.5))
        image[y-4:y+5, x-4:x+5, 0] = 250
    lo = cx-190 if right else cx+105
    image[60:64, lo:lo+85, 1] = 253 if full else 196
    return image


class RuleTests(unittest.TestCase):
    def setUp(self):
        params = {}
        for name, image in references().items():
            gray = image[:,:,0]
            light = np.argwhere(gray == 255)
            dark = np.argwhere(gray == 60)
            rng = np.random.default_rng(35)
            pairs = np.hstack([rng.choice(light, 120), rng.choice(dark, 120)])
            params[name] = (*gray.shape, pairs.tolist())
        classifier = patch("src.special_hud.references", return_value=params)
        classifier.start()
        self.addCleanup(classifier.stop)
        self.now = 100.
        clock = patch("src.detector.time", SimpleNamespace(monotonic=lambda: self.now))
        clock.start()
        self.addCleanup(clock.stop)
        self.left, self.right = TargetState(), TargetState()
        self.rules = BattleRules(self.left, self.right, SimpleNamespace(enable=lambda: None, score=lambda t: self.score))
        self.score = 0.
        self.rules.sides["left"].name = "sasuke"

    def test_estimate_corrected_only_by_matching_second_event(self):
        self.rules.drop("left", 100, 1)
        self.rules.resolve(101)
        self.now = 105
        self.rules.drop("left", 105, 1)
        self.assertEqual(self.left.display(), (10, True, False))
        self.score = .6
        self.rules.resolve(106)
        self.assertEqual(self.left.display(), (15, False, False))
        self.rules.drop("left", 107, 1)
        self.now = 120
        self.assertEqual(self.left.get_remaining(), 0)

    def test_no_sound_does_not_extend_timer(self):
        for t in [100, 105]:
            self.rules.drop("left", t, 1)
            self.rules.resolve(t+1)
        self.now = 112
        self.assertEqual(self.left.display(), (3, True, False))
        self.now = 115
        self.assertFalse(self.left.check_beep())
        self.assertEqual(self.left.display(), (0, False, False))

    def test_one_sound_cannot_confirm_both(self):
        self.score = .95
        self.rules.sides["right"].name = "sasuke"
        self.rules.drop("left", 100, 1)
        self.rules.drop("right", 100.1, 1)
        self.rules.resolve(101)
        self.assertTrue(self.left.display()[1] and self.right.display()[1])

    def test_mei(self):
        f = self.rules.sides["left"]
        f.name = "mei"
        self.rules.drop("left", 100, 1)
        self.now = 103
        self.assertEqual(self.left.get_remaining(), 12)
        for t in (102.9, 103):
            f.energy(read_hud(hud("mei", full=True), False), t)
        self.assertEqual(self.left.display(), (0, False, True))
        f.energy(read_hud(hud("mei"), False), 103.1)
        self.now = 103.3
        self.rules.drop("left", 103.1, 1)
        self.assertEqual(self.left.display(), (10, False, False))

    def test_mei_four_gold_no_net_drop_both_sides(self):
        for right, side in enumerate(("left", "right")):
            f = self.rules.sides[side]
            f.switch("mei")
            im = hud("mei", right, full=True)
            cx = 965 if right else 71
            for i in range(4):
                x = round(cx + (-1 if right else 1)*(44+i*16.5))
                im[65:74, x-4:x+5, :3] = (45,190,250)
            charged = read_hud(im, right)
            self.assertTrue(charged.gold and charged.full)
            for t in (99., 99.1, 99.9):
                f.energy(charged,t)
            lo = cx-190 if right else cx+105
            im[60:64,lo:lo+85,:] = 0
            drained = read_hud(im, right)
            self.assertTrue(drained.drained)
            f.energy(drained,100)
            self.assertEqual(f.state.display(), (0,False,True))
            self.now = 100.2
            f.energy(drained,self.now)
            self.assertEqual(f.state.display(), (10,False,False))
            self.assertAlmostEqual(f.state._cd_end_time,110.)
            self.now = 100.

    def test_mei_active_including_zero_beans(self):
        from src.special_hud import Reading, BeanObservation
        for count in (0, 1, 2, 3):
            for side, f in self.rules.sides.items():
                with self.subTest(side=side, beans=count):
                    self.now = 100.
                    f.switch("mei")
                    f.state.trigger(99.)
                    for t in (99.6, 99.7, 99.95):
                        f.energy(Reading("mei", BeanObservation(count), True, False), t)
                    self.assertEqual(f.state.display(), (0, False, True))
                    for t in (100., 100.1, 100.2, 100.4):
                        self.now = t
                        f.energy(Reading("mei", BeanObservation(count), False, False, drained=True), t)
                    self.assertEqual(f.state.display(), (10, False, False))
                    self.assertAlmostEqual(f.state._cd_end_time, 110.)
                    self.assertFalse(self.rules.drop(side, 100.45, 1))
                    self.assertAlmostEqual(f.state._cd_end_time, 110.)

    def test_mei_spent_bean_waits_for_confirmed_drop(self):
        from src.special_hud import Reading, BeanObservation
        f = self.rules.sides["left"]
        f.switch("mei")
        for t in (99.,99.1,99.95):
            f.energy(Reading("mei", BeanObservation(2), True, False), t)
        for t in (100.,100.2):
            f.energy(Reading("mei", BeanObservation(1), False, False, drained=True), t)
        self.assertEqual(self.left._cd_end_time, 0)
        self.now = 100.2
        self.assertTrue(self.rules.drop("left", 100., 1))
        self.assertAlmostEqual(self.left._cd_end_time, 110.)

    def test_mei_flash_or_ultimate_cannot_imply_special(self):
        from src.special_hud import Reading, BeanObservation
        f = self.rules.sides["right"]
        f.switch("mei")
        charged = Reading("mei", BeanObservation(4), True, False, gold=True)
        for t in (99., 99.1, 99.9):
            f.energy(charged,t)
        f.energy(Reading("mei",BeanObservation(4),False,False,drained=True,gold=True),100.)
        f.energy(charged,100.1)
        for t in (100.2,100.4,100.6):
            f.energy(Reading("mei",BeanObservation(0),False,False,drained=True), t)
        self.assertEqual(self.right._cd_end_time,0)

    def test_white_gain_spark_does_not_create_new_baseline(self):
        image = hud("sasuke")
        image[65:74,160:169,:3] = 255
        self.assertIsNone(read_hud(image, False).row.count)

    def test_duel_layout_simulation_and_scale(self):
        for right in (False, True):
            for name in ("sasuke", "mei"):
                im = cv2.resize(hud(name, right), (1920, 1080))
                r = read_hud(im, right)
                self.assertEqual((r.name,r.row.count,r.full), (name,3,False))

    def test_switch_and_flash(self):
        from src.config import Config
        det = SimpleNamespace(side="left", slot=Config().left_chakra, reset=lambda: None)
        def observe(t, im):
            self.rules.observe(SimpleNamespace(image=im,timestamp=t),det)
        observe(100, hud("sasuke"))
        self.rules.drop("left", 100, 1)
        observe(100.1, np.zeros_like(hud("sasuke")))
        self.assertTrue(self.left.display()[1])
        observe(100.2, hud("mei"))
        observe(100.3, hud("mei"))
        self.assertEqual(self.left.get_remaining(), 0)
        self.assertFalse(self.rules.pending)

    def test_audio(self):
        x = np.pad(audio_kernel().cumsum(), (1000, 500))
        self.assertGreater(sound_score(x*.4,16000), .95)
        self.assertEqual(sound_score(x*0,16000), 0)

    def test_delayed_sound_with_capture_lag(self):
        audio = OutputAudio(None)
        samples = np.zeros(32000, np.float32)
        samples[26000:29200] = audio_kernel().cumsum()
        audio.buffer = (101, 16000, samples)
        self.assertGreater(audio.score(100), .9)
        self.assertEqual(audio.score(99), 0.)

    def test_ultimate_does_not_replace_special_or_start_normal(self):
        self.rules.sides["left"].name = "mei"
        self.rules.sides["left"].charged_at = 98
        self.rules.sides["left"].last_full = 100
        self.left.trigger(96, special=True)
        for side in ("left", "right"):
            self.assertFalse(self.rules.drop(side, 100, 4))
        self.assertEqual(self.left.get_remaining(), 6)
        self.assertEqual(self.right.get_remaining(), 0)

    def test_scroll_only_shortens_matching_side(self):
        self.rules.sides["left"].name = None
        icon = references()["sage"]
        entry = SimpleNamespace(current=lambda: ((np.zeros_like(icon),), (icon,), (1,2)))
        self.rules.scrolls(SimpleNamespace(snapshot=lambda: (1, entry)))
        self.assertEqual(self.rules.reduced, {"right"})
        for side in ("left","right"):
            self.rules.drop(side, 100, 1)
        self.now = 114.4
        self.assertFalse(self.rules.drop("left", self.now, 1))
        self.assertTrue(self.rules.drop("right", self.now, 1))
        self.assertEqual(self.right.get_remaining(), 14)
        self.rules.scrolls(SimpleNamespace(snapshot=lambda: (2, None)))
        self.assertFalse(self.rules.reduced)

    def test_sasuke_rejects_purple_row_from_effect(self):
        from src.vision import BeanObservation
        flash = BeanObservation(4, ((114,85), (131,85), (147,85), (164,85)), .63, "purple")
        with patch("src.special_hud.read_row",return_value=flash):
            actual = read_hud(hud("sasuke"), False, frame=object(),
                              detector=SimpleNamespace(slot=None, side="left"))
        self.assertEqual(actual.row.count, 3)


class AlertTests(unittest.TestCase):
    def test_display_alert(self):
        from src.overlay import OverlayWindow
        from unittest.mock import Mock
        for seconds, enabled, special, estimated, ready, expected in [
            (1,True,False,False,False,1), (3,True,False,False,False,1),
            (15,True,False,False,False,1), (6,True,True,False,False,1),
            (12,True,True,False,False,0), (5,False,False,False,False,0),
            (4,True,False,True,False,0), (3,True,False,False,True,0)]:
            state = TargetState()
            view = Mock(state=state, _tracking_enabled=True, _hint_active=False,
                        show_timer=True, beep_enabled=enabled, beep_seconds=seconds)
            with patch('src.detector.time.monotonic', return_value=100) as now, patch('src.overlay.play_beep') as sound:
                state.trigger(100, estimated=estimated, special=special)
                state.set_ready(ready)
                for step in range(32):
                    now.return_value = 100 + step/2
                    OverlayWindow._update_display(view)
                    if sound.called:
                        self.assertLessEqual(state.get_remaining(), seconds)
                self.assertEqual(sound.call_count, expected)

    def test_legacy_alert_preferences(self):
        from src.beta_client import validate
        prefs = dict(plans=[dict(name="test",ids=[])], index=0, timer=True, scroll=True,
                     official=True, size=48, color="#00ff00", opacity=100, xy=[[8,16],[79,16]])
        validate(prefs, None)
        self.assertEqual((prefs["beep"], prefs["beepSeconds"]), (True,3))
        for bad in [0,16,True,1.5,"3"]:
            with self.assertRaises(ValueError):
                validate(dict(prefs, beepSeconds=bad), None)
        with self.assertRaises(ValueError):
            validate(dict(prefs, beep=1), None)
