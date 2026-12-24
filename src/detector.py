import math
import queue
import time
import threading
import logging
from dataclasses import dataclass

import cv2
import numpy as np

from src.capture import Frame
from src.chakra import RowTracker
from src.special_hud import BattleRules
from src.substitution_audio import OutputAudio
from src.config import ChakraSlot
from src.ocr import ocr_available, read_name, match_energy_bar_char
from src.vision import AdaptiveBeanDetector, BeanObservation, normalize_frame


logger = logging.getLogger(__name__)
# 30fps 下超过 250ms 的断帧不能继续累计同一次确认。
MAX_FRAME_GAP = 0.25
# 截图仍连续、仅豆槽短暂被特效挡住时保留基线。
FLASH_HOLD_SECONDS = 1.0
UNKNOWN_CONFIRM_GRACE = 0.12


class BackgroundNames(threading.Thread):
    """名字 OCR 只更新采样高度提示，不能占用豆数检测或预览线程。"""

    def __init__(self, stop_event, left_region, right_region):
        super().__init__(daemon=True, name="NameOCR")
        self.stop_event = stop_event
        self.regions = (left_region, right_region)
        self.requests = queue.Queue(maxsize=1)
        self.lock = threading.Lock()
        self.generation = 0
        self.result = None

    def invalidate(self):
        with self.lock:
            self.generation += 1
            self.result = None

    def request(self, frame):
        with self.lock:
            generation = self.generation
        try:
            self.requests.put_nowait((generation, frame))
        except queue.Full:
            pass

    def names(self, frame):
        with self.lock:
            result = self.result
        if result is None:
            return "", ""
        timestamp, shape, rect, names = result
        if shape != frame.image.shape[:2] or rect != frame.window_rect or not 0 <= frame.timestamp-timestamp <= 5:
            return "", ""
        return names

    def run(self):
        while not self.stop_event.is_set():
            try:
                generation, frame = self.requests.get(timeout=.05)
            except queue.Empty:
                continue
            with self.lock:
                valid = generation == self.generation
            if not valid or not 0 <= time.monotonic()-frame.timestamp <= MAX_FRAME_GAP:
                continue
            started = time.monotonic()
            try:
                left = read_name(frame, self.regions[0])
                if self.stop_event.is_set():
                    return
                right = read_name(frame, self.regions[1])
            except Exception:
                logger.exception("后台名字识别失败，保留豆数检测")
                continue
            with self.lock:
                if generation == self.generation and not self.stop_event.is_set():
                    self.result = (frame.timestamp, frame.image.shape[:2], frame.window_rect, (left, right))
            elapsed = time.monotonic()-started
            if elapsed > MAX_FRAME_GAP:
                logger.info("名字识别后台完成 elapsed_ms=%.0f，豆数检测不等待", elapsed*1000)


@dataclass(frozen=True)
class BeanChange:
    previous: int | None
    current: int
    observed_at: float


class TargetState:
    """单个目标的 CD 状态，线程安全"""

    def __init__(self):
        self._lock = threading.Lock()
        self._cd_end_time: float = 0
        self._beep_played: bool = True
        self._estimated = False
        self._ready = False
        self._started = 0.
        self._duration = 15.

    def clear(self):
        with self._lock:
            self._cd_end_time = self._started = 0.
            self._ready = self._estimated = False
            self._beep_played = True

    def set_ready(self, ready):
        with self._lock:
            self._ready = ready

    def confirm(self, at):
        with self._lock:
            if self._estimated and at >= self._started and at + self._duration > time.monotonic():
                self._started = at
                self._cd_end_time = at + self._duration
                self._estimated = self._beep_played = False
                return True
            return False

    def display(self):
        with self._lock:
            left = 0 if self._ready else max(0, math.ceil(self._cd_end_time-time.monotonic()))
            return left, self._estimated and left > 0, self._ready

    def trigger(self, observed_at: float | None = None, *, beans_spent: int | None = None,
                estimated=False, special=False, reduced=False) -> bool:
        now = time.monotonic()
        observed_at = now if observed_at is None else observed_at
        with self._lock:
            # 单豆下降保留采样误差。秘卷修正只应用于识别到它的一侧。
            tolerance = 0.1 if beans_spent == 1 else 0.0
            duration = (10 if special else 15) * (.9 if reduced else 1.)
            if (not special and observed_at < self._cd_end_time - tolerance) or observed_at + duration <= now:
                return False
            self._started = observed_at
            self._duration = duration
            self._cd_end_time = observed_at + duration
            self._estimated = self._beep_played = estimated
            self._ready = False
            return True

    def get_remaining(self) -> int:
        return self.display()[0]

    def check_beep(self, seconds=3) -> bool:
        """同一次已确认的冷却最多提醒一次，按浮窗显示的整秒判断。"""
        with self._lock:
            if self._ready or self._estimated or self._beep_played:
                return False
            if math.ceil(self._cd_end_time - time.monotonic()) != seconds:
                return False
            self._beep_played = True
            return True


class ChakraDetector:
    """单个目标的查克拉豆检测器"""

    def __init__(self, side: str, slot: ChakraSlot, confirmation_ms: int = 150):
        self.side = side
        self.slot = slot
        self._confirmation_seconds = confirmation_ms / 1000
        self._baseline: int | None = None
        self._candidate: int | None = None
        self._candidate_since: float = 0
        self._last_timestamp: float | None = None
        self._unknown_since: float | None = None
        self._candidate_hits = 0
        self._points: list[tuple[int, int]] = []

    def count_beans(self, frame: Frame, threshold: int, radius: int = 2, mode: str = "luminance", y_offset: int = 0) -> int:
        """通过采样计算当前豆数（支持亮度模式或色度模式）"""
        h, w = frame.image.shape[:2]

        base_x = int(w * self.slot.x_ratio)
        base_y = int(h * self.slot.y_ratio) + y_offset
        spacing = int(w * self.slot.spacing)

        points = []
        count = 0
        half = max(0, radius)

        if mode == "chroma":
            bgr = cv2.cvtColor(frame.image, cv2.COLOR_BGRA2BGR)
            for i in range(4):
                x = base_x + i * spacing
                y = base_y
                points.append((x, y))
                y1, y2 = max(0, y - half), min(h, y + half + 1)
                x1, x2 = max(0, x - half), min(w, x + half + 1)
                if x2 > x1 and y2 > y1:
                    patch = bgr[y1:y2, x1:x2]
                    mx = float(np.max(patch))
                    mn = float(np.min(patch))
                    if mx - mn > threshold:
                        count += 1
        else:
            gray = cv2.cvtColor(frame.image, cv2.COLOR_BGRA2GRAY)
            for i in range(4):
                x = base_x + i * spacing
                y = base_y
                points.append((x, y))
                y1, y2 = max(0, y - half), min(h, y + half + 1)
                x1, x2 = max(0, x - half), min(w, x + half + 1)
                if x2 > x1 and y2 > y1:
                    patch = gray[y1:y2, x1:x2]
                    brightness = float(np.mean(patch))
                    if brightness > threshold:
                        count += 1
        self._points = points
        return count

    def update(self, count: int, timestamp: float | None = None) -> BeanChange | None:
        """上升、下降及首次基线都按截图时间持续确认。"""
        timestamp = time.monotonic() if timestamp is None else timestamp
        if self._last_timestamp is not None:
            gap = timestamp - self._last_timestamp
            if gap <= 0:
                return None
            if gap > MAX_FRAME_GAP:
                self.reset()
        self._last_timestamp = timestamp
        if self._unknown_since is not None and timestamp - self._unknown_since > UNKNOWN_CONFIRM_GRACE:
            self.cancel_pending()
        self._unknown_since = None

        if count == self._baseline:
            self.cancel_pending()
            return None
        if count != self._candidate:
            self._candidate = count
            self._candidate_since = timestamp
            self._candidate_hits = 1
            return None
        self._candidate_hits += 1
        if timestamp - self._candidate_since < self._confirmation_seconds or self._candidate_hits < 3:
            return None

        change = BeanChange(self._baseline, count, self._candidate_since)
        self._baseline = count
        self.cancel_pending()
        return change

    def cancel_pending(self) -> None:
        self._candidate = None
        self._candidate_since = 0
        self._candidate_hits = 0

    def mark_unknown(self, timestamp: float) -> None:
        """未知不是零；连续截图中的短暂未知不会抹掉已确认豆数。"""
        if self._last_timestamp is not None and timestamp - self._last_timestamp > MAX_FRAME_GAP:
            self.reset()
        self._last_timestamp = timestamp
        if self._unknown_since is None:
            self._unknown_since = timestamp
        if timestamp - self._unknown_since > UNKNOWN_CONFIRM_GRACE:
            self.cancel_pending()

    def reset(self) -> None:
        """重置状态（转场/全屏特效后恢复基线）"""
        self._baseline = None
        self.cancel_pending()
        self._last_timestamp = None
        self._unknown_since = None


def detector_loop(
    frame_queue: queue.Queue,
    stop_event: threading.Event,
    left_state: TargetState,
    right_state: TargetState,
    threshold: int,
    left_slot: ChakraSlot,
    right_slot: ChakraSlot,
    sample_radius: int = 2,
    debounce_frames: int = 4,
    trigger_frames: int = 2,
    detection_mode: str = "adaptive",
    debug_mode: bool = False,
    energy_bar_names: list[str] | None = None,
    energy_bar_y_offset: int = 20,
    ocr_region_left: dict | None = None,
    ocr_region_right: dict | None = None,
    confirmation_ms: int = 150,
    scroll_tracker=None,
    audio=None,
) -> None:
    """检测循环，运行在独立线程中"""
    # 旧配置里的两个帧数字段保留兼容；这一版用 confirmation_ms 确认。
    left_detector = ChakraDetector("left", left_slot, confirmation_ms)
    right_detector = ChakraDetector("right", right_slot, confirmation_ms)
    transition_frames = 0
    left_y_offset = 0
    right_y_offset = 0
    left_ocr_name = ""
    right_ocr_name = ""
    do_ocr = detection_mode != "adaptive" and ocr_available() and energy_bar_names and ocr_region_left and ocr_region_right
    name_worker = BackgroundNames(stop_event, ocr_region_left, ocr_region_right) if do_ocr else None
    next_name_check = None
    name_layout = None
    if name_worker is not None:
        name_worker.start()
    last_timestamp: float | None = None
    last_layout = None
    loading = False
    adaptive_left = AdaptiveBeanDetector("left", left_slot, energy_bar_y_offset, threshold, sample_radius) if detection_mode == "adaptive" else None
    adaptive_right = AdaptiveBeanDetector("right", right_slot, energy_bar_y_offset, threshold, sample_radius) if detection_mode == "adaptive" else None
    unknown_since = {"left": None, "right": None}
    vision_known = {"left": None, "right": None}
    rows = (RowTracker("left", left_slot), RowTracker("right", right_slot))
    rules = BattleRules(left_state, right_state, audio if audio is not None else OutputAudio(stop_event))
    last_action = {"left": "warming", "right": "warming"}

    def reset_detectors(reason: str, reset_names=False) -> None:
        nonlocal next_name_check
        left_detector.reset()
        right_detector.reset()
        for row in rows:
            row.reset()
        vision_known.update(left=None, right=None)
        unknown_since.update(left=None, right=None)
        last_action.update(left="reset", right="reset")
        if reset_names and name_worker is not None:
            name_worker.invalidate()
            next_name_check = None
        logger.info("基线重建 reason=%s", reason)

    def apply_count(detector: ChakraDetector, state: TargetState, count: int, timestamp: float, observation: BeanObservation | None = None) -> None:
        change = detector.update(count, timestamp)
        if change is None:
            return
        detail = "" if observation is None else f" confidence={observation.confidence:.3f} palette={observation.palette} points={observation.centers}"
        if change.previous is None:
            last_action[detector.side] = "baseline"
            logger.info("[%s] 基线确认 count=%s%s", detector.side, change.current, detail)
        elif change.current > change.previous:
            last_action[detector.side] = f"up {change.previous}->{change.current}"
            logger.info("[%s] 豆数增加 %s->%s%s", detector.side, change.previous, change.current, detail)
        else:
            accepted = rules.drop(detector.side, change.observed_at, change.previous - change.current)
            last_action[detector.side] = f"{'CD' if accepted else 'blocked'} {change.previous}->{change.current}"
            logger.info(
                "[%s] %s %s->%s confirmation_ms=%.0f remaining=%s%s",
                detector.side, "启动CD" if accepted else (
                    "忽略奥义" if change.previous - change.current >= 4 else "拦截CD内重复下降"),
                change.previous, change.current,
                (timestamp - change.observed_at) * 1000, state.get_remaining(), detail,
            )

    def apply_observation(detector: ChakraDetector, state: TargetState, observation: BeanObservation, timestamp: float) -> None:
        side = detector.side
        detector._points = list(observation.centers)
        if observation.count is None:
            detector.mark_unknown(timestamp)
            last_action[side] = "unknown"
            if unknown_since[side] is None:
                unknown_since[side] = timestamp
                logger.info("[%s] 槽位无法确认，暂停触发", side)
            if timestamp - unknown_since[side] >= FLASH_HOLD_SECONDS and detector._baseline is not None:
                detector.reset()
                logger.info("[%s] 基线重建 reason=槽位持续不可见", side)
            vision_known[side] = False
            return
        if vision_known[side] is not True:
            logger.info("[%s] 定位确认 count=%s confidence=%.3f palette=%s points=%s", side, observation.count, observation.confidence, observation.palette, observation.centers)
            if unknown_since[side] is not None and detector._baseline is not None:
                logger.info("[%s] 闪屏后恢复 baseline=%s count=%s unknown_ms=%.0f", side, detector._baseline, observation.count, (timestamp-unknown_since[side])*1000)
        vision_known[side] = True
        unknown_since[side] = None
        if observation.relocated:
            detector.reset()
            last_action[side] = "relocated"
            logger.info("[%s] 基线重建 reason=豆槽重新定位 points=%s", side, observation.centers)
        apply_count(detector, state, observation.count, timestamp, observation)

    while not stop_event.is_set():
        try:
            frame = frame_queue.get(timeout=1)
        except queue.Empty:
            if last_timestamp is not None:
                reset_detectors("截图中断", reset_names=True)
                last_timestamp = None
                transition_frames = 0
            continue

        try:
            if time.monotonic() - frame.timestamp > MAX_FRAME_GAP:
                if last_timestamp is not None:
                    reset_detectors("过期截图", reset_names=True)
                last_timestamp = None
                transition_frames = 0
                continue
            if last_timestamp is not None:
                if frame.timestamp <= last_timestamp:
                    continue
                if frame.timestamp - last_timestamp > MAX_FRAME_GAP:
                    reset_detectors("断帧后恢复", reset_names=True)
                    transition_frames = 0
            last_timestamp = frame.timestamp

            # 按时间异步读取，不等待 OCR；实际断帧时仍严格重建基线。
            if name_worker is not None:
                current_name_layout = (frame.image.shape[:2], frame.window_rect)
                if name_layout != current_name_layout:
                    name_worker.invalidate()
                    name_layout = current_name_layout
                    next_name_check = None
                if next_name_check is None or frame.timestamp >= next_name_check:
                    name_worker.request(frame)
                    next_name_check = frame.timestamp + 2
                left_ocr_name, right_ocr_name = name_worker.names(frame)
                left_y_offset = energy_bar_y_offset if match_energy_bar_char(left_ocr_name, energy_bar_names) else 0
                right_y_offset = energy_bar_y_offset if match_energy_bar_char(right_ocr_name, energy_bar_names) else 0

            if scroll_tracker is not None:
                try:
                    scroll_tracker.observe(frame)
                    if hasattr(scroll_tracker, "snapshot"):
                        rules.scrolls(scroll_tracker)
                    visible = scroll_tracker.loading_visible is True
                    if visible and not loading:
                        reset_detectors("加载页")
                        rules.clear()
                        transition_frames = 0
                    loading = visible
                except Exception:
                    loading = False
                    logger.exception("加载页秘卷识别失败，保留计时检测")

            if time.monotonic() - frame.timestamp > MAX_FRAME_GAP:
                reset_detectors("检测处理超时")
                last_timestamp = None
                transition_frames = 0
                continue

            left_observation, right_observation = (
                (None if loading else rules.observe(frame, detector)) or row.observe(frame)
                for detector, row in zip((left_detector, right_detector), rows)
            )
            if rules.dimmed_at == frame.timestamp:
                left_detector.mark_unknown(frame.timestamp)
                right_detector.mark_unknown(frame.timestamp)
                continue
            # 确认实际豆槽后不再依赖姓名 OCR 的高度。旧采样回退时仍隔离高度变化。
            layout = (frame.image.shape[:2], left_y_offset if left_observation is None else 0,
                      right_y_offset if right_observation is None else 0)
            if last_layout is not None and layout != last_layout:
                reset_detectors("采样位置变化")
                if adaptive_left is not None:
                    adaptive_left.reset_location()
                    adaptive_right.reset_location()
                transition_frames = 0
            last_layout = layout

            if detection_mode == "adaptive":
                if left_observation is None or right_observation is None:
                    normalized = normalize_frame(frame)
                    left_observation = left_observation or adaptive_left.observe(frame, normalized)
                    right_observation = right_observation or adaptive_right.observe(frame, normalized)
                left_count, right_count = left_observation.count, right_observation.count
                if time.monotonic() - frame.timestamp > MAX_FRAME_GAP:
                    reset_detectors("识别处理超时")
                    last_timestamp = None
                    continue
                # 可靠的空槽可以是零；遮挡和特效只能是未知，不能算成零。
                if not loading:
                    apply_observation(left_detector, left_state, left_observation, frame.timestamp)
                    apply_observation(right_detector, right_state, right_observation, frame.timestamp)
            else:
                left_count = (left_observation.count if left_observation is not None else
                              left_detector.count_beans(frame, threshold, sample_radius, detection_mode, left_y_offset))
                right_count = (right_observation.count if right_observation is not None else
                               right_detector.count_beans(frame, threshold, sample_radius, detection_mode, right_y_offset))
                if time.monotonic() - frame.timestamp > MAX_FRAME_GAP:
                    reset_detectors("识别处理超时")
                    last_timestamp = None
                    continue
                # 结算动画会把两侧满豆同时读成 0 或 1，早于 VS 加载标志。
                both_dimmed = (left_detector._baseline == right_detector._baseline == 4
                                and left_count in (0, 1) and right_count in (0, 1))
                both_known = left_observation is not None and right_observation is not None
                if loading:
                    transition_frames = 0
                elif (left_count == 0 and right_count == 0 and not both_known) or both_dimmed:
                    transition_frames += 1
                    left_detector.cancel_pending()
                    right_detector.cancel_pending()
                    if transition_frames == 2:
                        reset_detectors("双侧连续两帧为零/转场" if left_count == right_count == 0
                                        else "双侧满豆同时骤降/转场")
                else:
                    transition_frames = 0
                    for detector, state, count, observation in (
                        (left_detector, left_state, left_count, left_observation),
                        (right_detector, right_state, right_count, right_observation),
                    ):
                        if observation is None:
                            apply_count(detector, state, count, frame.timestamp)
                        else:
                            apply_observation(detector, state, observation, frame.timestamp)

            rules.resolve(frame.timestamp)
            if debug_mode:
                print(
                    f"[{time.time():.1f}] L:{left_count} R:{right_count} "
                    f"LCD:{left_state.get_remaining()} RCD:{right_state.get_remaining()}"
                )
                # 可视化：采样点 + OCR 区域 + 识别结果
                debug_img = cv2.cvtColor(frame.image, cv2.COLOR_BGRA2BGR)
                h, w = debug_img.shape[:2]
                scale = min(800 / w, 600 / h)
                small = cv2.resize(debug_img, (int(w * scale), int(h * scale)))

                # 画 OCR 区域（蓝框）
                if do_ocr:
                    for region, name in [(ocr_region_left, left_ocr_name), (ocr_region_right, right_ocr_name)]:
                        rx = int(region["x_ratio"] * w * scale)
                        ry = int(region["y_ratio"] * h * scale)
                        rw_ = int(region["width_ratio"] * w * scale)
                        rh_ = int(region["height_ratio"] * h * scale)
                        cv2.rectangle(small, (rx, ry), (rx + rw_, ry + rh_), (255, 128, 0), 1)
                        if name:
                            cv2.putText(small, name, (rx, ry - 4),
                                        cv2.FONT_HERSHEY_SIMPLEX, 0.4, (255, 200, 0), 1)

                # 画采样点
                for det, color in [(left_detector, (0, 255, 0)), (right_detector, (255, 0, 255))]:
                    for px, py in det._points:
                        sx, sy = int(px * scale), int(py * scale)
                        cv2.circle(small, (sx, sy), 4, color, -1)

                # 显示偏移状态
                if detection_mode == "adaptive":
                    status_text = (
                        f"L:{left_count if left_count is not None else '?'} c:{left_observation.confidence:.2f} {left_observation.palette} {last_action['left']} "
                        f"R:{right_count if right_count is not None else '?'} c:{right_observation.confidence:.2f} {right_observation.palette} {last_action['right']}"
                    )
                else:
                    status_text = f"L-off:{left_y_offset} R-off:{right_y_offset} L-OCR:{left_ocr_name} R-OCR:{right_ocr_name}"
                cv2.putText(small, status_text, (4, small.shape[0] - 6),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.35, (200, 200, 200), 1)

                cv2.imshow("debug - 绿=左槽 紫=右槽 蓝框=OCR区域", small)
                cv2.waitKey(1)
        except Exception:
            reset_detectors("检测异常")
            last_timestamp = None
            transition_frames = 0
            logger.exception("检测失败，跳过本帧")

    if name_worker is not None:
        name_worker.join(timeout=1.2)
