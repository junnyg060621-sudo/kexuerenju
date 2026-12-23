"""截图订阅、前台输入、F8 停止与测时记录。未校准时不会发送输入。"""
import ctypes
from ctypes import wintypes
from datetime import datetime
import json
import logging
from pathlib import Path
import queue
import threading
import time

import cv2
import numpy as np

from src.ban_catalog import BanPlan, atomic_json
from src.ban_engine import BanEngine
from src.ban_diagnostics import BanDiagnostics
from src.ban_vision import BanVision, Calibration, rect_pixels
from src.capture import get_mumu_geometry

logger = logging.getLogger(__name__)
ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", INPUTUNION)]


class MouseInput:
    def __init__(self):
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
        self.user32.SendInput.restype = wintypes.UINT
        self.user32.GetForegroundWindow.restype = wintypes.HWND
        self.user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        self.user32.GetAncestor.restype = wintypes.HWND
        for name in ("IsWindowVisible", "IsIconic", "IsWindowEnabled"):
            getattr(self.user32, name).argtypes = [wintypes.HWND]
        self.user32.GetSystemMetrics.argtypes = [ctypes.c_int]

    def foreground(self, hwnd):
        root = self.user32.GetAncestor(hwnd, 2) or hwnd
        owner = self.user32.GetAncestor(root, 3) or root
        # MuMu renders into an owned Qt ToolSaveBits window; activation belongs
        # to its main owner. A sibling popup is NOT accepted merely for having
        # the same owner or process. Hidden/minimized/modal owners stay blocked.
        return bool(self.user32.IsWindowVisible(hwnd)
                    and self.user32.IsWindowVisible(owner)
                    and not self.user32.IsIconic(owner)
                    and self.user32.IsWindowEnabled(owner)
                    and self.user32.GetForegroundWindow() in (root, owner))

    def window_state(self, hwnd):
        root = self.user32.GetAncestor(hwnd, 2) or hwnd
        return {"game_hwnd": hwnd, "game_root": root,
                "game_owner": self.user32.GetAncestor(root, 3) or root,
                "foreground_hwnd": self.user32.GetForegroundWindow()}

    def button(self, flags):
        event = INPUT(type=0, mi=MOUSEINPUT(0, 0, 0, flags, 0, 0))
        if self.user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(INPUT)) != 1:
            raise OSError(ctypes.get_last_error(), "鼠标输入未发送")

    def move(self, x, y):
        # 虚拟桌面物理像素坐标，兼容副屏负坐标和高 DPI。
        left, top = self.user32.GetSystemMetrics(76), self.user32.GetSystemMetrics(77)
        width, height = self.user32.GetSystemMetrics(78), self.user32.GetSystemMetrics(79)
        nx, ny = round((x-left)*65535/max(width-1, 1)), round((y-top)*65535/max(height-1, 1))
        event = INPUT(type=0, mi=MOUSEINPUT(nx, ny, 0, 0xC001, 0, 0))
        if self.user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(INPUT)) != 1:
            raise OSError(ctypes.get_last_error(), "鼠标移动未发送")

    def click(self, point, guard):
        if not guard():
            return False
        self.move(*point)
        if not guard():
            return False
        self.button(0x0002)
        try:
            time.sleep(.045)
        finally:
            self.button(0x0004)
        return True

    def drag(self, start, end, guard, continuation_guard=None, *, fast=False):
        if not guard():
            return False
        self.move(*start)
        if not guard():
            return False
        self.button(0x0002)
        try:
            steps = 5 if fast else 6
            for index in range(1, steps+1):
                time.sleep(.016)
                if not (continuation_guard or guard)():
                    return False
                point = tuple(round(a+(b-a)*index/steps) for a, b in zip(start, end))
                self.move(*point)
        finally:
            self.button(0x0004)
        return True


class StopHotkey(threading.Thread):
    def __init__(self, callback, stop_event):
        super().__init__(daemon=True, name="BanF8Stop")
        self.callback, self.stop_event = callback, stop_event
        self.available = False
        self.error = ""

    def run(self):
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        while not user32.RegisterHotKey(None, 0xBA08, 0x4000, 0x77):
            if not self.error:
                self.error = "F8 被占用，请退出旧版或释放快捷键，正在自动重试"
                logger.warning("Ban %s", self.error)
            if self.stop_event.wait(2):
                return
        self.error = ""
        self.available = True
        logger.info("Ban 全局 F8 已注册")
        try:
            message = wintypes.MSG()
            while not self.stop_event.wait(.01):
                while user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
                    if message.message == 0x0312:
                        self.callback("已按 F8 停止")
        finally:
            user32.UnregisterHotKey(None, 0xBA08)
            self.available = False


class Recorder:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.writer = None
        self.path = None
        self.timestamps = []
        self.started = None
        self.last = 0
        self.size = None

    def add(self, frame):
        if self.started is None:
            self.directory.mkdir(parents=True, exist_ok=True)
            self.path = self.directory / (datetime.now().strftime("ban_%Y%m%d_%H%M%S_%f") + ".avi")
            self.size = (frame.image.shape[1], frame.image.shape[0])
            self.writer = cv2.VideoWriter(str(self.path), cv2.VideoWriter_fourcc(*"MJPG"), 15, self.size)
            if not self.writer.isOpened():
                raise OSError("无法创建校准录像")
            self.started = frame.timestamp
        if (frame.image.shape[1], frame.image.shape[0]) != self.size:
            raise ValueError("采集期间游戏窗口尺寸发生变化，请保持窗口大小再采集")
        if frame.timestamp - self.last >= 1/15:
            self.writer.write(np.ascontiguousarray(frame.image[:, :, :3]))
            self.timestamps.append(round(frame.timestamp-self.started, 4))
            self.last = frame.timestamp
        return frame.timestamp-self.started < 60

    def close(self):
        if self.writer is not None:
            self.writer.release()
            atomic_json(self.path.with_suffix(".json"), {"timestamps_seconds": self.timestamps,
                        "size": self.size, "fps": 15, "note": "逐帧真实采集时间见 timestamps_seconds，视频容器固定15fps"})
        return self.path


class BanRuntime(threading.Thread):
    def __init__(self, catalog, frames, shutdown):
        super().__init__(daemon=True, name="BanWorker")
        self.catalog, self.frames, self.shutdown = catalog, frames, shutdown
        self.cancel = threading.Event()
        self.cancel.set()
        self.commands = queue.Queue()
        self.lock = threading.Lock()
        self.state = {"status": "尚未开启自动 Ban", "active": False, "recording": False,
                      "selected": 0, "actual_count": None, "effective_targets": [],
                      "calibration": "缺少完整 Ban 阶段校准", "last_report": ""}
        self.latest = None
        self.calibration = None
        self.vision = None
        self.engine = None
        self.plan = None
        self.next_plan = None
        self.recorder = None
        self.trial_recorder = None
        self.trial_path = None
        self.report_saved = False
        self.mouse = None
        self.last_valid_time = 0
        self.acquired_foreground = False
        self.paused = False
        self.resume_after = None
        self.diagnostics = BanDiagnostics(self.catalog.data_dir / "diagnostics")
        self.last_diagnostic_time = float("-inf")
        self.last_guard_failure = ""
        self.diagnostic_detail = {}
        self._reset_round()

    def _reset_round(self):
        self.engine = None
        self.round_saw_outside = False
        self.round_started = None
        self.round_deadline = None
        self.slot_candidate = None
        self.slot_votes = 0
        self.last_observation_timestamp = float("-inf")
        self.round_expired = False

    def update(self, **values):
        with self.lock:
            changed = {key: value for key, value in values.items() if self.state.get(key) != value}
            self.state.update(values)
        if changed:
            self._trace("state", **changed)

    def _trace(self, event, **values):
        logger.info("Ban %s %s", event, json.dumps(values, ensure_ascii=False))
        try:
            self.diagnostics.event(event, **values)
            self._diagnostic_snapshot(force=True)
        except Exception:
            logger.exception("Ban 诊断记录失败")

    def _diagnostic_snapshot(self, force=False, **detail):
        return

    def snapshot(self):
        with self.lock:
            return dict(self.state)

    def arm(self, plan):
        # Queue before any diagnostic I/O so a later F8 cannot overtake arm.
        self.commands.put(("arm", BanPlan(list(plan.targets))))
        self._trace("arm_requested", slot_count="auto", priority=list(plan.targets))

    def change_plan(self, plan):
        self.commands.put(("change_plan", BanPlan(list(plan.targets))))

    def stop(self, reason="已停止自动 Ban"):
        self.cancel.set()  # 不等待工作线程，拖动过程中也立即撤销。
        self._trace("stop_requested", reason=reason)
        self.commands.put(("stop", reason))
        self.update(status=reason, active=False)

    def toggle_recording(self):
        self.commands.put(("record", None))

    def save_frame(self):
        self.commands.put(("screenshot", None))

    def load_saved_calibration(self):
        self.calibration = Calibration.builtin()
        self.update(calibration="本地识别参数已加载", status="请按优先级预选忍者，名额由游戏自动识别")

    def _finish_trial(self):
        if self.trial_recorder is not None:
            recorder, self.trial_recorder = self.trial_recorder, None
            self.trial_path = recorder.close()

    def _save_report(self):
        if self.report_saved or (self.engine.started_at if self.engine else self.round_started) is None:
            return
        self._finish_trial()
        path = self.catalog.data_dir / "reports" / (datetime.now().strftime("ban_%Y%m%d_%H%M%S_%f") + ".json")
        if self.engine is None:
            atomic_json(path, {"priority": list(self.plan.targets), "actual_count": self.snapshot()["actual_count"],
                              "targets": [], "final_selection": None, "input_sent": False,
                              "strategy": "clear_old_then_visible_first", "confirmation_feedback": False,
                              "status": self.snapshot()["status"],
                              "trial_video": str(self.trial_path) if self.trial_path else None,
                              "diagnostic_session": str(self.diagnostics.session) if self.diagnostics.session else None})
            self.report_saved = True
            self.update(last_report=str(path))
            return
        atomic_json(path, {"priority": list(self.plan.targets), "actual_count": self.engine.count,
                          "retained_defaults": sorted(self.engine.retained),
                          "targets": self.engine.priority, "final_selection": sorted(self.engine.selected),
                          "strategy": "clear_old_then_visible_first",
                          "old_selection_cleanup_verified": self.engine.cleanup_finished,
                          "all_targets_observed_selected": self.engine.targets <= self.engine.selected,
                          "confirmation_feedback": self.engine.confirmed, "status": self.engine.status,
                          "trial_video": str(self.trial_path) if self.trial_path else None,
                          "diagnostic_session": str(self.diagnostics.session) if self.diagnostics.session else None,
                          "events": self.engine.events, "catalog_sha256": self.catalog.digest})
        self.report_saved = True
        self.update(last_report=str(path))

    def _finish_recording(self):
        if self.recorder:
            recorder, self.recorder = self.recorder, None
            path = recorder.close()
            self.update(recording=False, capture_result=f"采集已保存：{path}" if path else "尚未收到游戏画面，未生成录像")

    def _command(self, kind, value):
        if kind == "change_plan":
            if self.cancel.is_set():
                return
            # Never fall back to a previous valid roster during incomplete edits.
            if value.validate(self.catalog):
                value = BanPlan()
            if self.round_started is None:
                self.plan = value
            else:
                self.next_plan = value if value != self.plan else None
            self.update(plan_deferred=self.next_plan is not None)
            return
        if kind == "stop":
            self.cancel.set()  # F8 may have arrived while a queued arm was being initialized.
            if self.engine:
                self.engine.stop(value)
            self.update(status=value, active=False)
            self._save_report()
        elif kind == "arm":
            error = value.validate(self.catalog)
            if error:
                raise ValueError(error)
            if not self.catalog.complete:
                raise ValueError("请先同步官网头像")
            if not self.calibration:
                raise ValueError("识别参数未就绪，请重新启动")
            self._save_report()
            self._finish_trial()
            self.diagnostic_detail = {}
            self.plan = value
            self.next_plan = None
            self.vision = BanVision(self.catalog, self.calibration)
            self._reset_round()
            self.report_saved = False
            self.trial_path = None
            self.cancel.clear()
            self.last_valid_time = time.monotonic()
            self.acquired_foreground = False
            self.paused = False
            self.resume_after = None
            self.update(active=True, plan_deferred=False, status="等待切回游戏，下一局自动识别 Ban 名额", selected=0,
                        actual_count=None, effective_targets=[])
        elif kind == "record":
            if self.recorder:
                self._finish_recording()
            else:
                self.recorder = Recorder(self.catalog.data_dir / "captures")
                self.update(recording=True, capture_result="正在采集，最长 60 秒；请完成一轮手动 Ban")
        elif kind == "screenshot":
            if self.latest is None or time.monotonic()-self.latest.timestamp > .5:
                raise ValueError("没有新鲜游戏画面，请显示 MuMu 游戏窗口")
            folder = self.catalog.data_dir / "captures"
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / (datetime.now().strftime("frame_%Y%m%d_%H%M%S_%f") + ".png")
            cv2.imencode(".png", self.latest.image[:, :, :3])[1].tofile(str(path))
            self.update(capture_result=f"完整画面已保存：{path}")

    def _pause(self):
        if self.cancel.is_set() or self.paused:
            return
        self.paused = True
        self.acquired_foreground = False
        self.resume_after = None
        self.slot_votes = 0
        self.slot_candidate = None
        self.vision.reset_motion()
        # 已发出的点击只保留用于核对反馈，拖动必须重新决定。
        if self.engine and self.engine.pending and self.engine.pending.kind == "scroll":
            self.engine.pending = None
        self._trace("game_paused")
        self.update(status="已暂停：切回 MuMu 后自动继续，F8 停止")

    def _guard(self, frame, geometry):
        self.last_guard_failure = ""
        if self.cancel.is_set() or self.shutdown.is_set():
            self.last_guard_failure = "用户停止或软件退出"
            return False
        if not 0 <= time.monotonic()-frame.timestamp <= .25:
            self.last_guard_failure = "游戏画面已超过 250 毫秒"
            return False
        if self.engine and self.engine.deadline is not None and time.monotonic() >= self.engine.deadline:
            self.last_guard_failure = "Ban 倒计时结束"
            return False
        if self.vision is not None and not self.vision.phase_visible(frame):
            self.last_guard_failure = "当前画面无法确认 Ban 阶段"
            return False
        current = get_mumu_geometry()
        if current is None or current.hwnd != geometry.hwnd or not self.mouse.foreground(current.hwnd):
            self.last_guard_failure = "游戏窗口失焦、最小化或被对话框阻挡"
            return False
        if current.game_rect != frame.window_rect:
            self.last_guard_failure = "游戏窗口或位置发生变化"
            return False
        return True

    def _drag_guard(self, frame, geometry):
        # 拖动时截图仍在更新。继续动作以最新帧核实阶段，不能一直用拖动前
        # 的旧帧，也不能放宽点击头像时的画面时效要求。
        with self.frames.mutex:
            latest = self.frames.queue[-1] if self.frames.queue else self.latest
        if latest is None or latest.timestamp < frame.timestamp:
            latest = frame
        return self._guard(latest, geometry)

    def _scroll_points(self, direction, frame, tiles, short_drag=False):
        """Start inside a freshly observed complete card, never in a gap."""
        if direction not in (-1, 1):
            return None
        left, top, right, bottom = frame.window_rect
        x, y, width, height = rect_pixels(self.calibration.data["viewport"], right-left, bottom-top)
        preferred_y = y+height*(.82 if direction > 0 else .18)
        preferred_x = x+width*.5
        margin = max(8, round(height*.08))
        candidates = []
        for tile in tiles:
            cx, cy = tile.center
            card_width, card_height = tile.size
            if (card_width < 16 or card_height < 16 or tile.selected is None or
                    cx-card_width/2 < x or cx+card_width/2 > x+width or
                    cy-card_height/2 < y or cy+card_height/2 > y+height):
                continue
            travel = round(card_height * 1.1) if short_drag else round(height * .64)
            end_y = max(y+margin, min(y+height-margin, cy-direction*travel))
            if direction*(cy-end_y) < max(24, card_height*.6):
                continue
            # Favor a row with room to drag, then a normal card near the
            # middle of the panel, away from its scrollbar and boundaries.
            score = (abs(cy-preferred_y), tile.selected is True, abs(cx-preferred_x))
            candidates.append((score, (left+cx, top+cy), (left+cx, top+end_y)))
        if not candidates:
            return None
        _, start, end = min(candidates, key=lambda entry: entry[0])
        return start, end

    def _execute(self, action, frame, geometry, tiles=()):
        guard = lambda: self._guard(frame, geometry)
        left, top, right, bottom = frame.window_rect
        if action.kind in ("select", "deselect"):
            return self.mouse.click((left+action.center[0], top+action.center[1]), guard)
        if action.kind == "confirm":
            x, y, w, h = rect_pixels(self.calibration.data["confirm"]["rect"], right-left, bottom-top)
            return self.mouse.click((left+x+w//2, top+y+h//2), guard)
        points = self._scroll_points(action.direction, frame, tiles, action.short_drag)
        if points is None:
            return None  # No safe avatar: wait for a new observation, don't guess.
        start, end = points
        if self.engine is not None:
            self.engine.record(time.monotonic(), "drag_path", start=start, end=end,
                               direction=action.direction, short_drag=action.short_drag,
                               target=self.engine.scan_target, anchor="observed_card_center")
        options = {"fast": True} if action.fast_drag else {}
        return self.mouse.drag(start, end, guard,
                               continuation_guard=lambda: self._drag_guard(frame, geometry), **options)

    def _prepare_round(self, observation, now):
        """Latch the real total twice before any destructive input; reset each round."""
        if observation.timestamp <= self.last_observation_timestamp or not 0 <= now-observation.timestamp <= .25:
            return False
        self.last_observation_timestamp = observation.timestamp
        if observation.phase is False:
            if self.engine and not self.engine.finished:
                self.engine.step(observation, now)
            self._save_report()
            self._finish_trial()
            self._reset_round()
            if self.next_plan is not None:
                self.plan, self.next_plan = self.next_plan, None
            self.last_observation_timestamp = observation.timestamp
            self.round_saw_outside = True
            self.report_saved = False
            self.trial_path = None
            self.update(status="等待进入 Ban 阶段，自动读取名额", plan_deferred=False, selected=0,
                        actual_count=None, effective_targets=[])
            return False
        if observation.phase is None:
            self.slot_votes = 0
            return False
        if not self.round_saw_outside:
            self.update(status="已在 Ban 阶段：等待下一局开始，避免中途误接管")
            return False
        if self.round_started is None:
            self.round_started = observation.timestamp
            self.round_deadline = self.round_started + 13
            self._trace("phase_enter", slot_count="auto")
        if observation.remaining is not None:
            self.round_deadline = min(self.round_deadline, observation.timestamp + observation.remaining)
        if self.engine is not None:
            self.engine.deadline = min(self.engine.deadline, self.round_deadline)
            if observation.total_slots is None:
                if now >= self.round_deadline:
                    self.engine.stop("倒计时结束，未全部完成")
                    self._save_report()
                self.update(status=self.engine.status if self.engine.finished else "等待重新核实本局 Ban 名额")
                return False
            return not self.engine.finished
        if now >= self.round_deadline or self.round_expired:
            self.round_expired = True
            self.update(status="倒计时结束：本局名额或预选未就绪，未发送操作")
            self._save_report()
            return False
        total = observation.total_slots
        if total not in (2, 3, 4, 5) or observation.free_slots is None or not 0 <= observation.free_slots <= total:
            self.slot_votes = 0
            self.update(status="正在识别本局 Ban 名额，尚未操作")
            return False
        self.slot_votes = self.slot_votes+1 if self.slot_candidate == total else 1
        self.slot_candidate = total
        if self.slot_votes < 2:
            self.update(status=f"正在核实本局 {total} 个 Ban 位，尚未操作")
            return False
        self.update(actual_count=total)
        if not self.plan.targets:
            self.update(status="预选名单为空，本局不操作",
                        effective_targets=[])
            return False
        targets = self.plan.targets[:total]
        self.engine = BanEngine(targets, total, [n.id for n in self.catalog.entries])
        self.engine.saw_outside = True
        self.engine.started_at = self.round_started
        self.engine.deadline = self.round_deadline
        self.engine.record(now, "phase_enter", detected_slots=total, priority=targets,
                           detection_seconds=round(now-self.round_started, 3))
        self.update(effective_targets=targets)
        self._trace("slot_count_verified", actual_count=total, targets=targets)
        return True

    def _process_automation(self, frame):
        if self.cancel.is_set() or self.vision is None:
            return
        geometry = get_mumu_geometry()
        if geometry is None or not self.mouse.foreground(geometry.hwnd):
            if self.acquired_foreground or self.paused:
                self._pause()
            else:
                self.update(status="已开启：等待切回 MuMu 游戏窗口")
                detail = self.mouse.window_state(geometry.hwnd) if geometry else {"game_hwnd": None}
                self._diagnostic_snapshot(window=detail)
            return
        if not self.acquired_foreground:
            self.acquired_foreground = True
            self._trace("game_foreground_acquired", **self.mouse.window_state(geometry.hwnd))
            if self.paused:
                self.paused = False
                self.resume_after = time.monotonic()
                self.update(status="已切回 MuMu，正在重新核对画面")
        if self.resume_after is not None:
            # 首帧可能在别的窗口仍位于前台时截取。
            if frame.timestamp <= self.resume_after:
                return
            self.resume_after = None
            self._trace("game_resumed")
        if geometry.game_rect != frame.window_rect:
            self.update(status="已开启：游戏窗口位置变化，等待新画面")
            return
        if not 0 <= time.monotonic()-frame.timestamp <= .25:
            self.update(status="已开启：等待新鲜游戏画面")
            return
        observation = self.vision.observe(frame)
        now = time.monotonic()
        # Slow first-time OCR must consume the original 13-second window,
        # even when that frame is too old to authorize mouse input.
        if observation.phase is True and self.round_saw_outside and self.round_started is None:
            self.round_started = observation.timestamp
            self.round_deadline = observation.timestamp + 13
            self._trace("phase_enter", slot_count="auto")
        if not 0 <= now-observation.timestamp <= .25:
            self.update(status="识别画面已过期，等待新画面")
            return
        detail = {"phase": observation.phase, "remaining": observation.remaining, "total_slots": observation.total_slots,
                  "free_slots": observation.free_slots, "stable": observation.stable,
                  "top": observation.top, **self.vision.diagnostics}
        self._diagnostic_snapshot(observation=detail)

        ready = self._prepare_round(observation, now)
        action = self.engine.step(observation, now) if ready else None
        if action and action.kind == "scroll":
            self.engine.record(now, "before_scroll", remaining=observation.remaining,
                               visible=self.vision.diagnostics.get("visible_tiles", []))
        if self.engine is not None:
            if ready:
                self.update(status=self.engine.status, selected=len(self.engine.selected & self.engine.targets))
            if self.engine.finished:
                self._save_report()
        if action:
            self._trace("action_requested", kind=action.kind, identity=action.identity, direction=action.direction)
            sent = self._execute(action, frame, geometry, observation.tiles)
            if sent is None:
                self.engine.pending = None
                self.engine.status = "等待完整忍者图标，再按住图标拖动"
                self.update(status=self.engine.status)
                self.engine.record(time.monotonic(), "input_deferred", kind=action.kind,
                                   reason="no_clear_complete_card_for_drag")
            elif sent:
                if action.kind == "scroll":
                    # 释放前积压的画面仍可能与拖动前完全一致。
                    self.vision.reset_motion()
                released = time.monotonic()
                if action.kind in ("select", "deselect"):
                    self.engine.card_released(released)
                self.engine.record(released, "input_sent", kind=action.kind, identity=action.identity)
                self._trace("input_sent", kind=action.kind, identity=action.identity)
            else:
                self.engine.record(time.monotonic(), "input_cancelled", kind=action.kind, identity=action.identity,
                                   reason=self.last_guard_failure)
                # 没有发送点击，或者拖动已释放。切回后只能从新观测生成动作。
                self.engine.pending = None
                if not self.cancel.is_set() and not self.shutdown.is_set():
                    self._pause()
                return

    def run(self):
        self.mouse = MouseInput()
        self.load_saved_calibration()
        try:
            while not self.shutdown.is_set():
                while not self.commands.empty():
                    kind, value = self.commands.get_nowait()
                    try:
                        self._command(kind, value)
                    except Exception as exc:
                        self.cancel.set()
                        self.update(status=str(exc), active=False)
                        logger.exception("Ban 命令失败")
                try:
                    frame = self.frames.get(timeout=.05)
                except queue.Empty:
                    if not self.cancel.is_set() and time.monotonic()-self.last_valid_time > 1:
                        if self.acquired_foreground or self.paused:
                            self._pause()
                        else:
                            self.update(status="已开启：等待 MuMu 游戏画面，请打开游戏并切回")
                            self._diagnostic_snapshot()
                    continue
                self.latest = frame
                self.last_valid_time = frame.timestamp
                try:
                    if self.recorder and not self.recorder.add(frame):
                        self._finish_recording()
                    self._process_automation(frame)
                except Exception as exc:
                    self.stop(f"自动 Ban 已停止：{exc}")
                    self._finish_recording()
                    logger.exception("Ban 工作线程失败")
        finally:
            self.cancel.set()
            if self.engine and not self.engine.finished:
                self.engine.stop("软件已退出")
            self._save_report()
            self._finish_trial()
            self._finish_recording()
            self.update(active=False, status="软件已退出")
