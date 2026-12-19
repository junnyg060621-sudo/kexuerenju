import os
import queue
import signal
import sys
import threading
import logging
from logging.handlers import RotatingFileHandler

import win32gui
import win32process
from PyQt6.QtWidgets import QApplication, QWidget, QMessageBox
from PyQt6.QtCore import QTimer, QSettings

from src.capture import capture_loop, get_mumu_geometry
from src.detector import detector_loop, TargetState
from src.overlay import OverlayWindow
from src.config import load_config, save_config, CONFIG_PATH
from src.scrolls import ScrollTracker
from src.ban_catalog import Catalog, atomic_json
from src.ban_runtime import BanRuntime, MouseInput, StopHotkey
from pathlib import Path


def overlay_foreground(focus, hwnd):
    if focus.foreground(hwnd):
        return True
    active = win32gui.GetForegroundWindow()
    if not active:
        # Windows 切换焦点时可能短暂没有前台窗口，保留正在拖动的浮窗。
        return isinstance(QWidget.mouseGrabber(), OverlayWindow)
    try:
        return win32process.GetWindowThreadProcessId(active)[1] == os.getpid()
    except win32gui.error:
        return False


def sync_overlays(overlays, enabled, geometry, foreground):
    visible = enabled and geometry is not None and foreground(geometry.hwnd)
    for overlay in overlays:
        overlay.set_tracking_enabled(visible)
        if visible:
            overlay.reposition(geometry.game_rect, geometry.fullscreen, geometry.monitor_rect, geometry.monitor_device)
            overlay.clear_hint()


def show_usage_notice(parent, settings):
    key = "notices/friendlyMatches"
    if settings.value(key, False, type=bool):
        return
    notice = QMessageBox(parent)
    notice.setWindowTitle("科学忍具 · 使用提醒")
    notice.setIcon(QMessageBox.Icon.Information)
    notice.setText("记替身功能仅供好友切磋使用。")
    notice.addButton("我知道了", QMessageBox.ButtonRole.AcceptRole)
    notice.exec()
    settings.setValue(key, True)
    settings.sync()
    if settings.status() != QSettings.Status.NoError:
        logging.warning("未能保存使用提醒状态")


def main(startup_check=None):
    from src.beta_client import BetaWindow
    config = load_config()
    if not CONFIG_PATH.exists():
        save_config(config)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[
            RotatingFileHandler(
                CONFIG_PATH.parent / "运行日志.log",
                maxBytes=1_000_000,
                backupCount=2,
                encoding="utf-8",
            ),
            logging.StreamHandler(),
        ],
    )
    logging.info(
        "科学忍具 build=1.0.3 启动 config=%s mode=%s confirmation_ms=%s CD=15s",
        CONFIG_PATH, config.detection_mode, config.confirmation_ms,
    )

    app = QApplication(sys.argv)

    frame_queue = queue.Queue(maxsize=1)
    ban_frames = queue.Queue(maxsize=1)
    stop_event = threading.Event()
    catalog = Catalog()
    ban_runtime = BanRuntime(catalog, ban_frames, stop_event)
    stop_hotkey = StopHotkey(ban_runtime.stop, stop_event)

    left_state = TargetState()
    right_state = TargetState()
    scroll_tracker = ScrollTracker()

    # 截图线程
    capture_thread = threading.Thread(
        target=capture_loop,
        args=(frame_queue, stop_event, (ban_frames,)),
        daemon=True,
    )

    # 检测线程
    detector_thread = threading.Thread(
        target=detector_loop,
        args=(
            frame_queue,
            stop_event,
            left_state,
            right_state,
            config.brightness_threshold,
            config.left_chakra,
            config.right_chakra,
            config.sample_radius,
            config.debounce_frames,
            config.trigger_frames,
            config.detection_mode,
            config.debug_mode and startup_check is None,
            config.energy_bar_names,
            config.energy_bar_y_offset,
            config.ocr_region_left,
            config.ocr_region_right,
            config.confirmation_ms,
            scroll_tracker,
        ),
        daemon=True,
    )

    workers = () if startup_check else (capture_thread, detector_thread, ban_runtime, stop_hotkey)
    if startup_check:
        from src.ban_vision import BanVision
        ban_runtime.load_saved_calibration()
        catalog.official_only = True
        if catalog.complete:
            BanVision(catalog, ban_runtime.calibration)
    for worker in workers:
        worker.start()

    # 叠加层窗口
    left_overlay = OverlayWindow("left", left_state, config)
    right_overlay = OverlayWindow("right", right_state, config)
    scroll_revision = 0
    overlays_enabled = True
    overlays = (left_overlay, right_overlay)
    focus = MouseInput()

    def set_overlays_enabled(enabled):
        nonlocal overlays_enabled
        overlays_enabled = enabled
        if not enabled:
            sync_overlays(overlays, False, None, focus.foreground)

    client = BetaWindow(catalog, ban_runtime, stop_hotkey, overlays, set_overlays_enabled, bool(startup_check))
    client.show()
    if not startup_check:
        show_usage_notice(client, QSettings("Kexuerenju", "Client"))
    if startup_check:
        def finish_startup_check():
            atomic_json(startup_check, {
                "mode": "startup_check_no_automation_armed",
                "web_ready": client.bridge.ready,
                "screenshot": client.grab().save(str(Path(startup_check).with_suffix(".png"))),
                "catalog_count": len(catalog.entries),
                "targets": client.bridge.plan.targets,
                "calibrated": ban_runtime.calibration is not None,
                "error": catalog.sync_error or catalog.load_error,
                "capture_thread_alive": capture_thread.is_alive(),
                "detector_thread_alive": detector_thread.is_alive(),
                "ban_thread_alive": ban_runtime.is_alive(),
                "name_ocr_thread_alive": any(t.name == "NameOCR" and t.is_alive() for t in threading.enumerate()),
                "preview_suppressed_for_check": config.debug_mode,
                "f8_registered": stop_hotkey.available,
                "game_frame_seen": ban_runtime.latest is not None,
                "runtime": ban_runtime.snapshot(),
            })
            app.quit()
        QTimer.singleShot(5000, finish_startup_check)

    # 科学忍具自身在前台时允许调整浮窗，自动 Ban 仍要求 MuMu 在前台。
    def sync_overlay_positions():
        nonlocal scroll_revision
        if not overlays_enabled:
            return
        try:
            geometry = get_mumu_geometry()
        except Exception:
            geometry = None
        sync_overlays(overlays, overlays_enabled, geometry, lambda hwnd: overlay_foreground(focus, hwnd))
        revision, scrolls = scroll_tracker.snapshot()
        if revision != scroll_revision and scrolls is not None:
            # 六人首轮取出场一号；换人双人加载页已直接截到本轮秘卷。
            left_icons, right_icons, ranks = scrolls.current()
            left_overlay.set_scrolls(left_icons, ranks[0])
            right_overlay.set_scrolls(right_icons, ranks[1])
            scroll_revision = revision

    status_timer = QTimer()
    status_timer.timeout.connect(sync_overlay_positions)
    if not startup_check:
        status_timer.start(120)

    # Ctrl+C 处理（Windows 上 signal 在主线程阻塞时可能不触发，
    # 用定时器定期让 Python 有机会检查信号）
    def handle_sigint(*args):
        # 安全退出：在事件循环下一轮调用 app.quit
        QTimer.singleShot(0, app.quit)

    signal.signal(signal.SIGINT, handle_sigint)

    # 定期泵送空回调，让 Python 有机会处理待处理信号
    pump_timer = QTimer()
    pump_timer.timeout.connect(lambda: None)
    pump_timer.start(200)

    try:
        app.exec()
    finally:
        stop_event.set()
        ban_runtime.cancel.set()
        for worker in workers:
            worker.join(timeout=2)
        if client.bridge.options.reset:
            from src.maintenance import clean
            clean(["settings"])


if __name__ == "__main__":
    main()
