"""Bounded local evidence for an armed Ban session, including failure before entry."""
from datetime import datetime
import json
from pathlib import Path
import threading

import cv2

from src.ban_catalog import atomic_json


class BanDiagnostics:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.session = None
        self.last_frame = float("-inf")
        self.frame_number = 0
        self.lock = threading.RLock()

    def start(self, plan):
        self.session = self.directory / datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        self.session.mkdir(parents=True, exist_ok=True)
        self.last_frame = float("-inf")
        self.frame_number = 0
        self.event("armed", priority=list(plan.targets), slot_count="auto")

    def event(self, event, **values):
        if self.session is None:
            return
        with self.lock, (self.session / "events.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"at": datetime.now().isoformat(timespec="milliseconds"),
                                     "event": event, **values}, ensure_ascii=False) + "\n")

    def frame(self, frame, detail):
        # Keep about the last 30 seconds. Only called with the game in front;
        # do not save other apps covering the game while waiting for focus.
        if self.session is None or frame.timestamp-self.last_frame < .5:
            return
        self.last_frame = frame.timestamp
        slot = self.frame_number % 60
        image = frame.image[:, :, :3]
        height, width = image.shape[:2]
        if width > 960:
            image = cv2.resize(image, (960, round(height*960/width)), interpolation=cv2.INTER_AREA)
        ok, encoded = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 78])
        if not ok:
            raise OSError("诊断画面保存失败")
        encoded.tofile(str(self.session / f"frame_{slot:02d}.jpg"))
        atomic_json(self.session / f"frame_{slot:02d}.json",
                    {"frame_number": self.frame_number, "timestamp": frame.timestamp,
                     "window_rect": frame.window_rect, **detail})
        self.frame_number += 1

    def snapshot(self, state):
        with self.lock:
            atomic_json(self.directory / "latest.json",
                        {"updated_at": datetime.now().isoformat(timespec="milliseconds"),
                         "session": str(self.session) if self.session else None, **state})
