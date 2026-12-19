"""离线自检。不会访问网络、游戏窗口或操作鼠标。"""
from pathlib import Path
import tempfile
import unittest
import run
import numpy as np
import cv2
from src.ban_catalog import Catalog, BanPlan
from src.ban_vision import Calibration, PortraitMatcher
from src.ban_engine import BanEngine, Observation, Tile
from src.ban_tracking import SelectionMarker
from src.features import ring, countdown
from src.chakra import _shapes
from src.vision import _templates


class ReleaseTests(unittest.TestCase):
    def test_empty_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = Catalog(data_dir=tmp)
            self.assertEqual(len(c.entries), 190)
            self.assertEqual(len(c.official_ids()), 189)
            self.assertFalse(c.complete)
            self.assertFalse(c.available)
            self.assertTrue(BanPlan(["A-103", "S-001"]).validate(c))
            self.assertTrue(BanPlan(["S-001", "S-001"]).validate(c))

    def test_corrupt_icon(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = Catalog(data_dir=tmp)
            p = c.official_icon(c.entries[0])
            p.parent.mkdir()
            p.write_bytes(b"not an icon")
            c.refresh_icons()
            self.assertFalse(c.available)
            p.write_bytes(cv2.imencode(".png", np.zeros((48,48,3),np.uint8))[1].tobytes())
            c.refresh_icons()
            self.assertEqual(len(c.available), 1)
            self.assertFalse(c.complete)

    def test_geometry(self):
        self.assertEqual(Calibration.builtin().supported_totals, {2,3,4,5})
        self.assertEqual(_shapes()["blue"].shape, (21,15))
        self.assertEqual(_templates()["gold_full"][0].shape, (31,21))
        self.assertIsNone(countdown(np.zeros((90,128,3),np.uint8))[0])
        marker = SelectionMarker(ring())
        self.assertTrue(marker.match(ring()))
        self.assertFalse(marker.match(np.zeros((64,64,3),np.uint8)))

    def test_tie(self):
        m = object.__new__(PortraitMatcher)
        m.ids = ["x", "y"]
        self.assertIsNone(m._winner(np.array([1.,1.]),.8,.08)[0])

    def test_slots(self):
        for n in (2,3,4,5):
            ids = list("ABCDE")[:n]
            engine = BanEngine(ids,n,ids)
            tiles = tuple(Tile(k,(100*i,50),True,1.) for i,k in enumerate(ids))
            engine.step(Observation(0,False,None,False),0)
            self.assertIsNone(engine.step(Observation(1,True,None,True,tiles,True,True,0,n),1))
            self.assertIsNone(engine.step(Observation(2,True,10,False,tiles,True,True,0,n),2))
            self.assertEqual(engine.step(Observation(3,True,9,True,tiles,True,True,0,n),3).kind,"confirm")
            engine.step(Observation(4,True,8,True,tiles,True,False,0,n),4)
            self.assertTrue(engine.confirmed)


if __name__=="__main__":
    unittest.main()

