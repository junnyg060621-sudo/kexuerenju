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
    def test_usage_notice_once_per_user(self):
        from unittest.mock import patch
        from PyQt6.QtCore import QSettings
        from src.main import show_usage_notice
        with tempfile.TemporaryDirectory() as tmp, patch("src.main.QMessageBox") as box:
            for profile in ("first", "first", "second"):
                store = QSettings(str(Path(tmp)/(profile+".ini")), QSettings.Format.IniFormat)
                show_usage_notice(None, store)
                del store
            self.assertEqual(box.return_value.exec.call_count, 2)
            box.return_value.setText.assert_called_with("记替身功能仅供好友切磋使用。")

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


class PartialBanTests(unittest.TestCase):
    def test_round_count_and_priority(self):
        from src.ban_runtime import BanRuntime
        with tempfile.TemporaryDirectory() as tmp:
            catalog = Catalog(data_dir=tmp)
            ids = [e.id for e in catalog.entries if e.name_confirmed][:5]
            self.assertFalse(BanPlan(ids[:1]).validate(catalog))
            self.assertTrue(BanPlan([]).validate(catalog))
            for n in range(2,6):
                for k in range(6):
                    worker = BanRuntime(catalog,None,None)
                    worker.round_saw_outside = True
                    worker.plan = BanPlan(ids[:k])
                    for t in (1,2):
                        obs = Observation(t,True,10,True,(),True,True,0,n)
                        self.assertEqual(worker._prepare_round(obs,t), t==2 and k>0)
                    if k:
                        self.assertEqual(worker.engine.priority,ids[:min(n,k)])
                    else:
                        self.assertIsNone(worker.engine)

    def test_partial_and_full_selections(self):
        for n in range(2,6):
            for k in range(1,n+1):
                targets=list("ABCDE")[:k]
                for initial in range(n+1):
                    for overlap in range(min(initial,k)+1):
                        other=["previous-0","G","H","I","J"][:initial-overlap]
                        pinned=other+targets[:overlap]
                        cards=pinned+targets[overlap:]+["Z"]
                        selected=set(pinned)
                        retained=set(other[:n-k])
                        engine=BanEngine(targets,n,cards)
                        engine.saw_outside=True
                        confirmed=False
                        removed=[]
                        for step in range(14):
                            t=1+step*.2
                            tiles=tuple(Tile(None if key.startswith("previous-") else key,
                                             (i*80,40),key in selected,1.,key if key in pinned else None)
                                        for i,key in enumerate(cards))
                            obs=Observation(t,True,9,True,tiles,True,not confirmed,n-len(selected),n)
                            action=engine.step(obs,t)
                            if not action:
                                break
                            if action.kind=="deselect":
                                self.assertIn(action.identity,set(other)-retained)
                                selected.remove(action.identity)
                                removed.append(action.identity)
                            elif action.kind=="select":
                                self.assertIn(action.identity,targets)
                                self.assertNotIn(action.identity,selected)
                                self.assertLess(len(selected),n)
                                selected.add(action.identity)
                            else:
                                self.assertEqual(action.kind,"confirm")
                                self.assertEqual(len(selected),n)
                                self.assertTrue(set(targets)<=selected)
                                confirmed=True
                        self.assertEqual(selected,set(targets)|retained)
                        self.assertEqual(len(removed),max(0,k-overlap-(n-initial)))
                        self.assertEqual(engine.confirmed,len(selected)==n)
                        if len(selected)<n:
                            self.assertIn("手动",engine.status)

    def test_missing_target_never_locks(self):
        engine=BanEngine(["X"],3,["A","B","C","X"])
        engine.saw_outside=True
        for t in (1,2,3):
            tiles=tuple(Tile(k,(80*i,10),i<2 or t==1) for i,k in enumerate("ABC"))
            action=engine.step(Observation(t,True,10,True,tiles,True,True,int(t>1),3),t)
            self.assertEqual(action.kind,"deselect" if t==1 else "scroll")
        self.assertEqual(engine.selected,{"A","B"})
        self.assertIsNone(engine.step(Observation(4,True,0,True,tiles,True,True,1,3),4))
        self.assertFalse(engine.confirmed)


class FiveCounterTests(unittest.TestCase):
    def test_five_shape(self):
        from src.ban_counter_ocr import looks_like_five
        from PIL import ImageFont
        for font in ["arialbd.ttf","segoeui.ttf","msyhbd.ttc"]:
            face = ImageFont.truetype(font,80)
            for d in "0123456789":
                glyph = face.getmask(d,mode="L")
                arr = np.asarray(glyph,np.uint8).reshape(glyph.size[::-1])
                x,y,w,h = cv2.boundingRect(arr)
                normalized = cv2.resize(arr[y:y+h,x:x+w],(24,40))
                self.assertEqual(bool(looks_like_five(normalized)),d=="5",(font,d))


class UpdateTests(unittest.TestCase):
    def test_official_only(self):
        from src import updates as u
        repo = u.REPOSITORY
        tag = "v1.1.0"
        asset = dict(name=u.PACKAGE, digest="sha256:"+"a"*64, size=500,
                     browser_download_url=f"https://github.com/{repo}/releases/download/{tag}/{u.PACKAGE}")
        info = dict(tag_name=tag, assets=[asset])
        self.assertEqual(u.release(info,repo)["tag"],tag)
        for change in (dict(draft=True),dict(prerelease=True),dict(tag_name="v1.0.0"),dict(tag_name="v2.0.0-beta.1")):
            self.assertIsNone(u.release(dict(info,**change),repo))
        for change in (dict(digest=""),dict(browser_download_url="https://example.org/"),dict(size=-1)):
            with self.assertRaises(ValueError):
                u.release(dict(info,assets=[dict(asset,**change)]),repo)

    def test_download(self):
        import io, hashlib, threading
        from unittest.mock import patch
        from src import updates as u
        content = b"sample"*30000
        info = dict(tag="v1.1.0",url="https://example.org/",size=len(content),
                    digest=hashlib.sha256(content).hexdigest())
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cancel = threading.Event()
            with patch.object(u.urllib.request,"urlopen",return_value=io.BytesIO(content)):
                with self.assertRaises(u.CancelledError):
                    u.download(info,root,cancel,lambda n,t:cancel.set())
            self.assertFalse(list(root.iterdir()))
            cancel.clear()
            with patch.object(u.urllib.request,"urlopen",return_value=io.BytesIO(content[::-1])):
                with self.assertRaises(ValueError):
                    u.download(info,root,cancel,lambda n,t:None)
            self.assertFalse(list(root.iterdir()))
            progress=[]
            with patch.object(u.urllib.request,"urlopen",return_value=io.BytesIO(content)):
                result=u.download(info,root,cancel,lambda n,t:progress.append(n/t))
            self.assertEqual(result.read_bytes(),content)
            self.assertTrue(0<progress[0]<progress[-1]==1)

if __name__=="__main__":
    unittest.main()

