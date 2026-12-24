from PyQt6.QtWidgets import QWidget, QLabel
from PyQt6.QtCore import Qt, QTimer, QRectF
from PyQt6.QtGui import QPainter, QColor, QFont, QMouseEvent, QPixmap, QImage, QPainterPath, QGuiApplication

from src.detector import TargetState
from src.config import Config, load_config, save_config


def logical_fullscreen_rect(rect, monitor_rect, monitor_device):
    """Win32 截图用物理像素，Qt 窗口位置用逻辑像素，按目标屏幕换算。"""
    screens = QGuiApplication.screens()
    device = monitor_device.rsplit("\\", 1)[-1]
    screen = next((screen for screen in screens if screen.name().rsplit("\\", 1)[-1] == device), None)
    if screen is None and monitor_rect is not None and screens:
        ml, mt, mr, mb = monitor_rect
        # Qt 有时返回显示器型号而非 DISPLAY1，按物理尺寸及屏幕位置对应。
        matches = [screen for screen in screens if abs(screen.geometry().width()*screen.devicePixelRatio()-(mr-ml)) <= 4
                   and abs(screen.geometry().height()*screen.devicePixelRatio()-(mb-mt)) <= 4]
        screen = min(matches or screens, key=lambda item: abs(item.geometry().x()-ml)+abs(item.geometry().y()-mt))
    if screen is None or monitor_rect is None:
        return rect
    origin = screen.geometry()
    scale = screen.devicePixelRatio()
    ml, mt, _, _ = monitor_rect
    left, top, right, bottom = rect
    return (round(origin.x()+(left-ml)/scale), round(origin.y()+(top-mt)/scale),
            round(origin.x()+(right-ml)/scale), round(origin.y()+(bottom-mt)/scale))

try:
    import winsound

    def play_beep():
        try:
            winsound.Beep(1000, 150)
            return True
        except (OSError, RuntimeError):
            return False
except ImportError:

    def play_beep():
        return False


class OverlayWindow(QWidget):
    """单个倒计时叠加窗口，跟随模拟器窗口"""

    def __init__(self, side: str, state: TargetState, config: Config):
        super().__init__()
        self.side = side
        self.state = state
        self._dragging = False
        self._tracking_enabled = True
        self._drag_offset = (0, 0)
        self._scrolls = ()
        self.show_timer = self.show_scroll = True
        self.text_color = "#00ff00"
        self.label_width = 80
        self.relative_position = None
        self._scroll_rank = None
        self._display_key = None
        self._fullscreen = False
        self._anchor_rect = None
        full_offset = config.left_fullscreen_offset if side == "left" else config.right_fullscreen_offset
        self._fullscreen_offset_x, self._fullscreen_offset_y = full_offset

        offset = config.left_offset if side == "left" else config.right_offset
        self._offset_x = offset[0]
        self._offset_y = offset[1]

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFixedSize(136, 64)

        self._label = QLabel(self)
        self._label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._label.setFont(QFont("Consolas", 36, QFont.Weight.Bold))
        self._label.setGeometry(0, 0, 80, 60)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._update_display)
        self._timer.start(100)  # 100ms 刷新

        self.beep_enabled = True
        self.beep_seconds = 3
        self._hint_active = False
        self._last_window_rect: tuple[int, int, int, int] | None = None

        if self.state.get_remaining() <= 0:
            self.hide()

    def configure(self, prefs):
        self.show_timer, self.show_scroll = prefs["timer"], prefs["scroll"]
        self.beep_enabled = prefs.get("beep", True)
        self.beep_seconds = prefs.get("beepSeconds", 3)
        self.text_color = prefs["color"]
        self.setWindowOpacity(prefs["opacity"] / 100)
        font = QFont("Consolas", 36, QFont.Weight.Bold)
        font.setPixelSize(prefs["size"])
        self._label.setFont(font)
        self.label_width = max(54, self._label.fontMetrics().horizontalAdvance("00")+16) if self.show_timer else 0
        height = max(64, self._label.fontMetrics().height()+8)
        self.setFixedSize(self.label_width + (56 if self.show_scroll else 0) or 1, height)
        self._label.setGeometry(0, 0, self.label_width, height)
        self._label.setVisible(self.show_timer)
        self._display_key = None
        self.update()

    def set_tracking_enabled(self, enabled):
        self._tracking_enabled = enabled
        if not enabled:
            if self._dragging:
                self._dragging = False
                self.releaseMouse()
            self.hide()

    def show_hint(self, text: str) -> None:
        if not self._tracking_enabled:
            return
        if self._dragging or (self._hint_active and self._label.text() == text):
            return
        self._hint_active = True
        self._label.setText(text)
        self._label.setStyleSheet("color: #ff4444; font-size: 12px; background: transparent;")
        self.setFixedSize(120, 60)
        self._label.setGeometry(0, 0, 120, 60)
        self.show()

    def reposition(self, window_rect: tuple[int, int, int, int], fullscreen=False, monitor_rect=None, monitor_device="") -> None:
        """根据模拟器窗口位置更新叠加层位置"""
        self._last_window_rect = window_rect
        anchor_rect = logical_fullscreen_rect(window_rect, monitor_rect, monitor_device) if fullscreen else window_rect
        if self._dragging:
            if self._fullscreen == fullscreen:
                self._anchor_rect = anchor_rect
            return
        self._fullscreen = fullscreen
        self._anchor_rect = anchor_rect
        w_left, w_top, w_right, w_bottom = anchor_rect
        ox, oy = (self._fullscreen_offset_x, self._fullscreen_offset_y) if fullscreen else (self._offset_x, self._offset_y)
        if self.side == "left" or ox >= 0:
            x = w_left + ox
        else:
            x = w_right + ox
        y = w_top + oy
        if self.relative_position is not None:
            px, py = self.relative_position
            x = w_left + round((w_right-w_left)*px/100)
            y = w_top + round((w_bottom-w_top)*py/100)
        if fullscreen or self.relative_position is not None:
            x = max(w_left, min(x, w_right-self.width()))
            y = max(w_top, min(y, w_bottom-self.height()))
        if self.x() != x or self.y() != y:
            self.move(x, y)
        if fullscreen and self.isVisible() and QGuiApplication.platformName() == "windows":
            # MuMu 全屏也可能置顶；只提高辅助自身层级，不能抢走游戏焦点。
            import win32gui
            import win32con
            try:
                win32gui.SetWindowPos(int(self.winId()), win32con.HWND_TOPMOST, 0, 0, 0, 0,
                                     win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE)
            except win32gui.error:
                self.raise_()

    def clear_hint(self) -> None:
        # 普通跟随不能每 500ms 隐藏/重设窗口，只有提示状态才需恢复布局。
        if not self._hint_active:
            self._update_display()
            return
        if self._dragging:
            return
        self._hint_active = False
        self.setFixedSize(136, 64)
        self._label.setGeometry(0, 0, 80, 60)
        self._label.setFont(QFont("Consolas", 36, QFont.Weight.Bold))
        self._display_key = None
        self._update_display()

    def simulator_missing(self, hint: str = "") -> None:
        if self._dragging:
            return
        self._last_window_rect = None
        if hint:
            self.show_hint(hint)
        else:
            self.hide()

    def set_scrolls(self, icons, rank: int | None = 1) -> None:
        """GUI 线程接收当前上场忍者的 BGRA 秘卷图标与出场序号。"""
        pixmaps = []
        for icon in icons[:1]:
            h, w = icon.shape[:2]
            image = QImage(icon.data, w, h, icon.strides[0], QImage.Format.Format_ARGB32).copy()
            pixmaps.append(QPixmap.fromImage(image))
        self._scrolls = tuple(pixmaps)
        self._scroll_rank = rank if self._scrolls else None
        self.update()

    def _update_display(self) -> None:
        if not self._tracking_enabled:
            self.hide()
            return
        if self._hint_active or self._last_window_rect is None:
            return

        if hasattr(self.state, "display"):
            remaining, estimated, ready = self.state.display()
        else:
            remaining, estimated, ready = self.state.get_remaining(), False, False

        if (self.show_timer and self.beep_enabled and not estimated and not ready
                and remaining == self.beep_seconds and self.state.check_beep(self.beep_seconds)):
            play_beep()

        color = "#00ff00" if ready else ("#ff4444" if 0 < remaining <= 3 else self.text_color)
        key = (remaining, color, estimated)
        if key != self._display_key:
            self._label.setStyleSheet(f"color: {color}; background: transparent;")
            font = self._label.font()
            font.setStretch(78 if estimated else 100)
            self._label.setFont(font)
            self._label.setText(str(remaining) + ("?" if estimated else ""))
            self._display_key = key
            self.update()
        if not self.isVisible():
            self.show()

    def paintEvent(self, event) -> None:
        if self._hint_active:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 150))
        painter.drawRoundedRect(4, 4, self.width()-8, self.height()-8, 8, 8)
        if not self.show_scroll:
            return
        rect = QRectF(self.label_width+8, 6, 40, 40)
        painter.save()
        path = QPainterPath()
        path.addEllipse(rect)
        painter.setClipPath(path)
        if self._scrolls:
            painter.drawPixmap(rect.toRect(), self._scrolls[0])
        else:
            painter.fillRect(rect, QColor(70, 70, 70, 180))
        painter.restore()
        painter.setPen(QColor("#eeeeee"))
        caption = str(self._scroll_rank) if self._scroll_rank is not None else "秘卷" if self._scrolls else "?"
        painter.setFont(QFont("Microsoft YaHei" if caption == "秘卷" else "Consolas", 9))
        painter.drawText(QRectF(rect.x(), 46, 40, 15), Qt.AlignmentFlag.AlignCenter, caption)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self._dragging = True
            self._drag_offset = (event.position().x(), event.position().y())
            self.grabMouse()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging:
            new_x = int(event.globalPosition().x() - self._drag_offset[0])
            new_y = int(event.globalPosition().y() - self._drag_offset[1])
            self.move(new_x, new_y)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._dragging:
            self._dragging = False
            self.releaseMouse()
            self.relative_position = None
            self._save_position()
            if hasattr(self, "position_changed"):
                self.position_changed()

    def _save_position(self) -> None:
        rect = self._anchor_rect
        if rect is None:
            return
        w_left, w_top, w_right, _ = rect
        x = self.x()
        y = self.y()
        current_x = self._fullscreen_offset_x if self._fullscreen else self._offset_x
        if self.side == "left" or current_x >= 0:
            offset_x = x - w_left
        else:
            offset_x = x - w_right
        offset_y = y - w_top

        cfg = load_config()
        if self._fullscreen:
            self._fullscreen_offset_x, self._fullscreen_offset_y = offset_x, offset_y
            if self.side == "left":
                cfg.left_fullscreen_offset = (offset_x, offset_y)
            else:
                cfg.right_fullscreen_offset = (offset_x, offset_y)
        elif self.side == "left":
            self._offset_x, self._offset_y = offset_x, offset_y
            cfg.left_offset = (offset_x, offset_y)
        else:
            self._offset_x, self._offset_y = offset_x, offset_y
            cfg.right_offset = (offset_x, offset_y)
        save_config(cfg)
