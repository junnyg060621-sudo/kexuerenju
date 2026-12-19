"""科学忍具 Windows 客户端。游戏输入全部由 BanRuntime 负责。"""
from pathlib import Path
import os
import threading
from concurrent.futures import Future

from PyQt6.QtCore import QSize, Qt, QTimer, QUrl
from PyQt6.QtGui import QDesktopServices, QIcon, QPixmap, QFontDatabase, QFont
from PyQt6.QtWidgets import (QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
                            QPushButton, QComboBox, QListWidget, QListWidgetItem, QAbstractItemView,
                            QCheckBox, QFrame, QFileDialog, QMessageBox, QDialog, QFormLayout,
                            QDialogButtonBox, QApplication, QScrollArea)

from src.ban_catalog import BanPlan
from src.ban_official import download, EXISTING

STYLE = """
QMainWindow, QDialog { background: #101622; color: #eef3fb; }
QWidget { color: #eef3fb; font-family: 'Microsoft YaHei UI'; font-size: 13px; }
QLabel#Title { font-size: 27px; font-weight: 700; }
QLabel#Section { font-size: 17px; font-weight: 600; }
QLabel#Muted { color: #9faec4; }
QLabel#Notice { background: #282335; color: #e8c994; border-radius: 8px; padding: 12px; }
QFrame#Panel { background: #192232; border: 1px solid #2d394d; border-radius: 12px; }
QScrollArea { background: #101622; border: none; }
QWidget#PriorityViewport { background: #101622; }
QLineEdit, QComboBox { background: #0e1520; border: 1px solid #3d4c64; border-radius: 7px; padding: 9px; }
QComboBox QAbstractItemView { background: #192232; selection-background-color: #3a577c; }
QListWidget { background: #101622; border: none; outline: none; }
QListWidget::item { border: 1px solid #29354a; background: #192232; border-radius: 8px; padding: 6px; }
QListWidget::item:selected { border: 2px solid #5ee0b7; background: #203f40; }
QListWidget::item:hover { background: #27344a; }
QPushButton { background: #2b3a51; border: 1px solid #425574; border-radius: 7px; padding: 9px 12px; }
QPushButton:hover { background: #3a4d69; }
QPushButton:disabled { color: #7b899e; background: #222d3c; border-color: #2d394d; }
QPushButton#Primary { background: #63dfb6; color: #10251d; font-weight: 700; border: none; }
QPushButton#Primary:disabled { background: #28483f; color: #849c95; }
QPushButton#Stop { background: #54303a; border-color: #8a4857; color: #ffd3da; }
QScrollBar:vertical { background: #101622; width: 10px; }
QScrollBar::handle:vertical { background: #44536a; border-radius: 5px; min-height: 25px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
QCheckBox { spacing: 8px; }
"""


def label(text, style=None):
    widget = QLabel(text)
    if style:
        widget.setObjectName(style)
    widget.setWordWrap(True)
    return widget


class NameDialog(QDialog):
    def __init__(self, catalog, ninja, parent=None):
        super().__init__(parent)
        self.catalog, self.ninja = catalog, ninja
        self.setWindowTitle(f"核对头像 · {ninja.id}")
        self.setMinimumWidth(480)
        layout = QVBoxLayout(self)
        picture = QLabel()
        if catalog.official_icon(ninja).is_file():
            picture.setPixmap(QPixmap(str(catalog.official_icon(ninja))).scaled(180, 180, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(picture)
        layout.addWidget(label("请按这个具体头像核对角色和版本。普通形态请填“普通”，不要将同一角色的不同版本合并。", "Muted"))
        form = QFormLayout()
        self.character = QLineEdit(ninja.character)
        self.form = QLineEdit(ninja.form)
        self.aliases = QLineEdit("、".join(ninja.aliases))
        self.confirmed = QCheckBox("已确认角色名、具体形态与头像对应")
        self.confirmed.setChecked(ninja.name_confirmed)
        form.addRow("角色名", self.character)
        form.addRow("具体形态", self.form)
        form.addRow("别名（顿号分隔）", self.aliases)
        layout.addLayout(form)
        layout.addWidget(self.confirmed)
        if ninja.sources:
            source = ninja.sources[0]
            layout.addWidget(label(f"核对来源：{source['file']} · 截图第 {source['row']} 行第 {source['column']} 个\n此处是素材来源，不是游戏页码。", "Muted"))
        if ninja.reference:
            layout.addWidget(label(f"官方资料编号：{ninja.reference['official_id']}\n{ninja.reference['review']}", "Muted"))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def save(self):
        try:
            aliases = [item.strip() for item in self.aliases.text().replace(",", "、").split("、") if item.strip()]
            self.catalog.rename(self.ninja.id, self.character.text(), self.form.text(), aliases, self.confirmed.isChecked())
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "尚未保存", str(exc))
            return
        self.accept()
