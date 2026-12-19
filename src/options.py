import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import threading
from concurrent.futures import Future

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (QApplication, QFileDialog, QMessageBox, QDialog,
                             QLabel, QPushButton, QVBoxLayout, QCheckBox)
from .maintenance import ROOT, VERSION, REPOSITORY, OPTIONS, inventory, clean, shortcut, link_for
from .ban_catalog import atomic_json
from . import updates


def ask(parent, title, text):
    return QMessageBox.question(parent,title,text,QMessageBox.StandardButton.Yes |
                                QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)==QMessageBox.StandardButton.Yes


class Options:
    def __init__(self, bridge):
        self.b = bridge
        self.window = bridge.parent()
        self.file = ROOT / OPTIONS
        self.running = False
        self.cancel = None
        self.available = None
        self.reset = False
        self.opts = {}
        try:
            obj = json.loads(self.file.read_bytes())
            if isinstance(obj,dict):
                self.opts = obj
        except (ValueError,OSError):
            pass
        if REPOSITORY and self.opts.get("auto",True) and not bridge.checking:
            QTimer.singleShot(3500,lambda:self.check(True))

    def busy(self):
        s = self.b.runtime.snapshot()
        return self.b.checking or self.b.pending or self.b.task or s["active"] or s["recording"]

    def job(self, fn, done, silent=False, failed=None):
        if self.running:
            self.b.message.emit("更新任务正在进行")
            return
        result=Future()
        self.running=True
        def work():
            try:
                result.set_result(fn())
            except Exception as exc:
                result.set_exception(exc)
        def poll():
            if not result.done():
                QTimer.singleShot(300,poll)
                return
            self.running=False
            try:
                done(result.result())
            except Exception as exc:
                if failed:
                    failed(exc)
                elif not silent:
                    self.b.message.emit(str(exc))
        threading.Thread(target=work,daemon=True).start()
        QTimer.singleShot(300,poll)

    def tag(self):
        return self.available["tag"] if self.available else ""

    def check(self, auto=False):
        if self.running or self.b.checking:
            return
        if not auto:
            self.b.message.emit("正在检查正式版更新…")

        def show(item):
            if auto and not self.opts.get("auto", True):
                return
            self.available = item
            self.b.updateStatus.emit(self.tag())
            if not item and not auto:
                self.b.message.emit("已是最新正式版")
        self.job(updates.check,show,auto)

    def download(self):
        item = self.available
        if not item or self.running:
            return
        if self.busy():
            self.b.message.emit("请先停止自动 Ban 或采集，等待同步完成")
            return
        folder = QFileDialog.getExistingDirectory(self.window,"选择安装包下载目录",str(ROOT.parent))
        if not folder:
            return
        cancel = self.cancel = threading.Event()
        def progress(n,total):
            self.b.transfer.emit(json.dumps([n,total]))
        progress(0,item["size"])
        def failed(exc):
            self.cancel = None
            self.b.transfer.emit("[]")
            self.b.message.emit("已取消下载" if cancel.is_set() else "下载失败，请重试。"+str(exc))
        def done(path):
            self.cancel = None
            self.b.transfer.emit("[]")
            self.b.message.emit("校验通过，请退出科学忍具后运行安装包")
            subprocess.Popen(["explorer.exe", "/select,", str(path)])
        self.job(lambda:updates.download(item,Path(folder),cancel,progress),done,failed=failed)

    def cancel_download(self):
        if self.cancel:
            self.cancel.set()
            self.b.transfer.emit("[-1]")

    def open(self):
        if self.busy() or self.running:
            return "请先停止自动 Ban、采集或等待同步和更新完成"
        dialog=QDialog(self.window)
        dialog.setWindowTitle("工具管理")
        dialog.setMinimumWidth(390)
        layout=QVBoxLayout(dialog)
        layout.setSpacing(12)
        layout.setContentsMargins(24,22,24,22)
        dialog.setStyleSheet("QDialog{background:#18191f} QLabel,QCheckBox{color:#ededf0;font-size:14px} QPushButton{background:#32343e;color:white;padding:9px;border-radius:6px} QPushButton:hover{background:#545765}")
        def button(text,fn):
            btn=QPushButton(text)
            def safe():
                try:
                    fn()
                except Exception as exc:
                    QMessageBox.warning(dialog,"操作未完成",str(exc))
            btn.clicked.connect(safe)
            layout.addWidget(btn)
            return btn
        def toggle():
            owned=link_for()[1]
            path=shortcut(not owned)
            search.setText("加入 Windows 搜索" if owned else "移除本版搜索入口")
            QMessageBox.information(dialog,"Windows 搜索","已移除本版入口" if owned else f"已添加 {path.stem}，索引更新可能需要一点时间。")
        layout.addWidget(QLabel(f"科学忍具   {VERSION}"))
        search=button("移除本版搜索入口" if link_for()[1] else "加入 Windows 搜索",toggle)
        auto=QCheckBox("启动时检查正式版更新" if REPOSITORY else "尚未绑定发布仓库，自动检查暂不可用")
        auto.setEnabled(bool(REPOSITORY))
        auto.setChecked(bool(REPOSITORY) and bool(self.opts.get("auto",True)))
        def change(on):
            self.opts["auto"]=on
            atomic_json(self.file,self.opts)
        auto.toggled.connect(change)
        layout.addWidget(auto)
        button("检查更新",lambda:(dialog.accept(),self.check()))
        size=QLabel()
        layout.addWidget(size)
        def refresh():
            files=inventory()
            size.setText(f"本地数据   {sum(p.stat().st_size for group in files.values() for p in group)/1048576:.2f} MB（含图鉴）")
        refresh()
        def clear(key,label):
            files=inventory()[key]
            if not files:
                QMessageBox.information(dialog,label,"没有可清理的文件")
            elif ask(dialog,label,f"将永久删除 {len(files)} 个文件，确定继续？"):
                if key=="log":
                    for h in logging.getLogger().handlers:
                        if isinstance(h,logging.FileHandler):
                            h.acquire()
                            try:
                                h.close()
                            finally:
                                h.release()
                clean([key])
                if key=="history":
                    self.b.reports.emit("[]")
                refresh()
        for key,label in (("log","清理运行日志"),("media","删除手动录像和截图"),("history","清空对局记录")):
            button(label,lambda k=key,l=label:clear(k,l))
        def reset():
            if ask(dialog,"恢复默认设置","将清除预选方案、浮窗配置和更新偏好并退出。保留图鉴和对局记录。"):
                self.reset=True
                dialog.accept()
                QApplication.quit()
        button("恢复默认设置并退出",reset)
        dialog.exec()
        return ""
