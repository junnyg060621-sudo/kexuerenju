"""WASAPI output loopback. Only the latest two seconds live in RAM."""
import logging
import json
import threading
import time
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

RATE = 16000


@lru_cache(maxsize=1)
def references():
    return json.loads(Path(__file__).with_name("special_features.json").read_bytes())


@lru_cache(maxsize=1)
def audio_kernel():
    # Each vote compares two pairs of changes. No recording is stored.
    votes = np.asarray(references()["votes"], np.float32)
    indices = np.random.default_rng(104).permutation(4*len(votes)).reshape(-1, 4)
    kernel = np.empty(indices.size, np.float32)
    kernel[indices] = votes[:, None] * [1, -1, 1, -1]
    return kernel


def sound_score(samples, rate):
    """Search for the ~200 ms tail of the substitution effect, irrespective of gain."""
    if len(samples) < rate * .21:
        return 0.
    if rate != RATE:
        samples = cv2.resize(samples.reshape(1, -1), (round(len(samples)*RATE/rate), 1),
                             interpolation=cv2.INTER_AREA)[0]
    x = np.diff(samples).astype(np.float32)
    ref = audio_kernel()
    if np.max(np.abs(x)) < 1e-6:
        return 0.
    return float(cv2.matchTemplate(x[None, :], ref[None, :], cv2.TM_CCORR_NORMED).max())


class OutputAudio:
    def __init__(self, stop):
        self.stop = stop
        self.until = 0.
        self.thread = None
        self.buffer = None

    def enable(self):
        self.until = time.monotonic() + 2
        if self.thread is None or not self.thread.is_alive():
            self.thread = threading.Thread(target=self._run, daemon=True, name="GameOutput")
            self.thread.start()

    def _run(self):
        while not self.stop.is_set() and time.monotonic() < self.until:
            try:
                import pyaudiowpatch as pa
                with pa.PyAudio() as audio:
                    device = audio.get_default_wasapi_loopback()
                    if not device.get("isLoopbackDevice"):
                        raise RuntimeError("未找到播放设备回环")
                    rate = int(device["defaultSampleRate"])
                    channels = device["maxInputChannels"]
                    logging.info("替身音效回环采样率=%d 声道=%d", rate, channels)
                    step = rate // 40
                    stream = audio.open(format=pa.paFloat32, input=True, channels=channels,
                                        rate=rate, input_device_index=device["index"],
                                        frames_per_buffer=step)
                    try:
                        buf = np.empty(0, np.float32)
                        while not self.stop.is_set() and time.monotonic() < self.until:
                            raw = stream.read(step, exception_on_overflow=False)
                            end = time.monotonic() - stream.get_read_available()/rate
                            block = np.frombuffer(raw, np.float32).reshape(-1, channels)
                            buf = np.concatenate((buf, block[:, :2].mean(axis=1)))[-2*rate:]
                            self.buffer = (end, rate, buf)
                    finally:
                        stream.close()
            except Exception:
                logging.exception("系统播放音频不可用，保留问号计时")
                self.stop.wait(5)
            finally:
                self.buffer = None

    def score(self, at):
        snapshot = self.buffer
        if snapshot is None:
            return 0.
        end, rate, buf = snapshot
        # Match only this drop. Keep capture latency separate from the timer origin.
        start = len(buf) + round((at + .06 - end)*rate)
        finish = start + round(.90*rate)
        if finish <= 0 or start >= len(buf):
            logging.info("替身音效窗口缺失 end_delta=%.3f", end-at)
            return 0.
        # Keep an integral number of milliseconds so resampling a short read
        # cannot stretch the reference and destroy sample-level correlation.
        samples = buf[max(start, 0):finish]
        block = max(1, rate // 100)
        return sound_score(samples[:len(samples)//block*block], rate)

