import queue
import time
import threading
import logging
import os
from dataclasses import dataclass

import mss
import numpy as np
import win32gui
import win32api
import win32process


logger = logging.getLogger(__name__)


@dataclass
class Frame:
    image: np.ndarray
    timestamp: float
    window_rect: tuple[int, int, int, int]  # left, top, right, bottom


@dataclass(frozen=True)
class GameGeometry:
    hwnd: int
    window_rect: tuple[int, int, int, int]
    game_rect: tuple[int, int, int, int]
    fullscreen: bool = False
    monitor_rect: tuple[int, int, int, int] | None = None
    monitor_device: str = ""


def fit_fullscreen_game(rect, monitor_rect):
    """MuMu 的 16:9 游戏在超宽/较方显示器上居中，排除全屏黑边。"""
    left, top, right, bottom = rect
    ml, mt, mr, mb = monitor_rect
    w, h = right-left, bottom-top
    mw, mh = mr-ml, mb-mt
    fills_height = abs(top-mt) <= 4 and abs(bottom-mb) <= 4 and w >= mw*.65
    fills_width = abs(left-ml) <= 4 and abs(right-mr) <= 4 and h >= mh*.65
    fullscreen = fills_height or fills_width
    if not fullscreen:
        return rect, False
    if w/h > 16/9 + .01:
        game_w = round(h*16/9)
        left += (w-game_w)//2
        right = left+game_w
    elif w/h < 16/9 - .01:
        game_h = round(w*9/16)
        top += (h-game_h)//2
        bottom = top+game_h
    return (left, top, right, bottom), True


def _geometry(hwnd):
    rect = _get_window_rect(hwnd)
    if rect is None:
        return None
    try:
        monitor = win32api.MonitorFromWindow(hwnd, 2)
        info = win32api.GetMonitorInfo(monitor)
        monitor_rect = tuple(info["Monitor"])
        game_rect, fullscreen = fit_fullscreen_game(rect, monitor_rect)
        return GameGeometry(hwnd, rect, game_rect, fullscreen, monitor_rect, info["Device"])
    except Exception:
        return GameGeometry(hwnd, rect, rect)


def _enum_mumu_hwnd() -> int | None:
    """优先实际游戏视口，不能因为窗口层叠顺序改变而选到管理器。"""

    def pid(hwnd):
        try:
            return win32process.GetWindowThreadProcessId(hwnd)[1]
        except Exception:
            return None

    top_windows = []
    win32gui.EnumWindows(lambda hwnd, values: values.append(hwnd), top_windows)
    # GetWindowText 对本进程窗口会同步请求 GUI 线程；截图线程与 GUI
    # 同时枚举时可能互相等待。辅助窗口不可能是 MuMu，先按进程排除。
    own_pid = os.getpid()
    top_windows = [hwnd for hwnd in top_windows if pid(hwnd) != own_pid]
    game_pids = {pid(hwnd) for hwnd in top_windows if win32gui.GetWindowText(hwnd) in ("MuMu安卓设备", "MuMuNxDevice")}
    game_pids.discard(None)

    def enum_callback(hwnd, results):
        if win32gui.IsWindowVisible(hwnd) and not win32gui.IsIconic(hwnd):
            title = win32gui.GetWindowText(hwnd)
            associated = bool(game_pids) and pid(hwnd) in game_pids
            if "MuMu" in title or associated:
                rect = _get_window_rect(hwnd)
                if rect is None:
                    return
                width, height = rect[2] - rect[0], rect[3] - rect[1]
                if width < 320 or height < 180:
                    return
                if title == "MuMuNxDevice":
                    priority = 100
                elif title == "MuMu安卓设备":
                    priority = 80
                elif associated and (geometry := _geometry(hwnd)) is not None and geometry.fullscreen:
                    # 同一游戏进程的无标题全屏宿主，不能误选到管理器。
                    priority = 90
                elif "MuMu" in title and 1.65 <= width / height <= 2.1:
                    priority = 10
                else:
                    # 当前管理器窗口为 860x580，不是游戏画面。
                    return
                results.append((priority, width * height, -hwnd, hwnd))

    def enum_top(hwnd, results):
        enum_callback(hwnd, results)
        if ("MuMu" in win32gui.GetWindowText(hwnd) or pid(hwnd) in game_pids) and win32gui.IsWindowVisible(hwnd):
            # 部分 MuMu 版本进入全屏后把游戏视口改成子窗口。
            try:
                win32gui.EnumChildWindows(hwnd, enum_callback, results)
            except Exception:
                pass

    hwnds = []
    for hwnd in top_windows:
        enum_top(hwnd, hwnds)
    return max(hwnds)[-1] if hwnds else None


def _get_window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    """获取窗口矩形，窗口无效时返回 None"""
    try:
        if not win32gui.IsWindow(hwnd) or win32gui.IsIconic(hwnd):
            return None
        return win32gui.GetWindowRect(hwnd)
    except Exception:
        return None


def publish_latest(frame_queue: queue.Queue, frame: Frame) -> None:
    """各订阅者独立保留最新帧，慢消费者不能阻塞截图线程。"""
    try:
        frame_queue.put_nowait(frame)
    except queue.Full:
        try:
            frame_queue.get_nowait()
        except queue.Empty:
            pass
        try:
            frame_queue.put_nowait(frame)
        except queue.Full:
            pass


def capture_loop(frame_queue: queue.Queue, stop_event: threading.Event, subscribers=()) -> None:
    """截图循环，运行在独立线程中"""
    sct = mss.mss()
    hwnd: int | None = None
    last_check = None
    last_logged_rect = None

    try:
        while not stop_event.is_set():
            # 查找或重新查找窗口
            now = time.monotonic()
            if hwnd is None or not win32gui.IsWindow(hwnd) or last_check is None or now - last_check >= 1:
                try:
                    selected = _enum_mumu_hwnd()
                except Exception:
                    logger.exception("无法枚举模拟器窗口，稍后重试")
                    stop_event.wait(1)
                    continue
                if selected != hwnd:
                    hwnd = selected
                    last_logged_rect = None
                last_check = now

            if hwnd is None:
                time.sleep(1)
                continue

            geometry = _geometry(hwnd)
            if geometry is None:
                time.sleep(0.5)
                continue

            rect = geometry.game_rect
            left, top, right, bottom = rect
            if geometry != last_logged_rect:
                logger.info("截图游戏窗口 hwnd=%s title=%s size=%sx%s rect=%s fullscreen=%s window_rect=%s", hwnd, win32gui.GetWindowText(hwnd), right-left, bottom-top, rect, geometry.fullscreen, geometry.window_rect)
                last_logged_rect = geometry
            monitor = {
                "left": left, "top": top,
                "width": right - left, "height": bottom - top,
            }

            try:
                captured_at = time.monotonic()
                img = sct.grab(monitor)
            except Exception:
                time.sleep(1 / 30)
                continue

            frame = Frame(
                image=np.array(img),
                timestamp=captured_at,
                window_rect=rect,
            )

            publish_latest(frame_queue, frame)
            for subscriber in subscribers:
                publish_latest(subscriber, frame)

            time.sleep(1 / 30)
    finally:
        sct.close()


def is_mumu_running() -> bool:
    return _enum_mumu_hwnd() is not None


def get_mumu_rect() -> tuple[int, int, int, int] | None:
    geometry = get_mumu_geometry()
    return None if geometry is None else geometry.game_rect


def get_mumu_geometry() -> GameGeometry | None:
    hwnd = _enum_mumu_hwnd()
    if hwnd is None:
        return None
    return _geometry(hwnd)
