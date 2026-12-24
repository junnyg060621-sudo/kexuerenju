"""Local-only desktop UI. Workers and the global stop key stay outside Chromium."""
import base64
import json
import logging
import re
import threading
import time
from concurrent.futures import Future
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QObject, QTimer, QUrl, Qt, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QIcon, QColor, QDesktopServices
from PyQt6.QtWebChannel import QWebChannel
from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import QMessageBox, QMainWindow

from src.ban_catalog import BanPlan, atomic_json
from src.ban_client import NameDialog
from src.ban_official import download

UI = Path(__file__).resolve().parents[1] / "prototype"


def validate(p, catalog):
    # Older client.json files have no audio preferences.
    p.setdefault("beep", True)
    p.setdefault("beepSeconds", 3)
    if (type(p["beep"]) is not bool or type(p["beepSeconds"]) is not int
            or not 1 <= p["beepSeconds"] <= 15):
        raise ValueError("提示音时间必须为 1 至 15 秒")
    relative = p.get("relative", [False, False])
    if not isinstance(relative, list) or len(relative) != 2 or not all(type(x) == bool for x in relative):
        raise ValueError("浮窗定位参数无效")
    if not isinstance(p["plans"], list) or not 0 <= p["index"] < len(p["plans"]) or type(p["index"]) != int:
        raise ValueError("方案索引无效")
    for item in p["plans"]:
        ids = item["ids"]
        if (not isinstance(item["name"], str) or not 1 <= len(item["name"].strip()) <= 16
                or not isinstance(ids, list) or len(ids) > 5 or len(set(ids)) != len(ids)
                or not all(i in catalog.by_id for i in ids)):
            raise ValueError("方案名称或忍者编号无效")
    if (not re.fullmatch("#[0-9a-fA-F]{6}", p["color"])
            or any(type(p[k]) != bool for k in ("timer", "scroll", "official"))
            or not 24 <= p["size"] <= 64 or type(p["size"]) != int
            or not 25 <= p["opacity"] <= 100 or type(p["opacity"]) != int
            or not isinstance(p["xy"], list) or len(p["xy"]) != 2
            or any(not isinstance(pair, list) or len(pair) != 2 or not all(0 <= v <= 100 for v in pair)
                                       for pair in p["xy"])):
        raise ValueError("浮窗参数无效")
    return BanPlan(p["plans"][p["index"]]["ids"])


def history(catalog):
    result = []
    for path in sorted((catalog.data_dir / "reports").glob("ban_*.json"), reverse=True)[:100]:
        try:
            r = json.loads(path.read_bytes())
            targets = r["targets"]
            if not 1 <= len(targets) <= 5 or not set(targets) <= catalog.by_id.keys():
                continue
            count = r.get("actual_count") or max(2, len(targets))
            if type(count) is not int or not max(2,len(targets)) <= count <= 5:
                continue
            stamp = datetime.strptime(path.stem[4:19], "%Y%m%d_%H%M%S")
            result.append(dict(time=stamp.strftime("%m-%d  %H:%M:%S"), targets=targets, count=count,
                               selected=[i for i in targets if i in (r["final_selection"] or [])],
                               confirmed=r["confirmation_feedback"] is True,
                               duration=round(max((float(e["time"]) for e in r["events"]), default=0), 1)))
        except (ValueError, KeyError, TypeError, OSError):
            logging.warning("跳过无法读取的对局 %s", path.name)
    return result


class LocalPage(QWebEnginePage):
    def acceptNavigationRequest(self, url, kind, main):
        return main and url.scheme() == "data" and kind in (self.NavigationType.NavigationTypeTyped, self.NavigationType.NavigationTypeOther)


class Bridge(QObject):
    status = pyqtSignal(str)
    roster = pyqtSignal(str)
    reports = pyqtSignal(str)
    transfer = pyqtSignal(str)
    updateStatus = pyqtSignal(str)
    message = pyqtSignal(str)

    def __init__(self, parent, catalog, runtime, hotkey, overlays, enabled, checking):
        super().__init__(parent)
        self.catalog, self.runtime, self.hotkey = catalog, runtime, hotkey
        self.overlays, self.enabled, self.checking = overlays, enabled, checking
        self.path = catalog.data_dir / "client.json"
        self.plan, self.error = BanPlan.load(catalog.data_dir)
        self.prefs = dict(plans=[dict(name="默认方案", ids=self.plan.targets)], index=0,
                          timer=True, beep=True, beepSeconds=3, scroll=True, official=True, size=48, opacity=100,
                          color="#00ff00", xy=[[8, 16], [79, 16]])
        try:
            p = json.loads(self.path.read_bytes()) if self.path.exists() else self.prefs
            self.plan = validate(p, catalog)
            self.prefs = p
        except (ValueError, TypeError, KeyError, AttributeError, OSError) as exc:
            self.error = f"请检查本地方案文件，已保护原文件 {exc}"
            self.prefs["plans"][0]["ids"] = []
        self.task = self.previous = self.last_report = None
        self.ready = self.pending = False
        for i, overlay in enumerate(overlays):
            overlay.position_changed = lambda index=i: self.manual_position(index)
        self.apply()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        from src.options import Options
        self.options = Options(self)
        self.timer.start(200)

    def manual_position(self, index):
        if not self.error:
            self.prefs.setdefault("relative", [False, False])[index] = False
            try:
                atomic_json(self.path, self.prefs)
            except OSError as exc:
                self.message.emit(f"位置保存失败 {exc}")

    def apply(self):
        self.catalog.official_only = True
        self.enabled(self.prefs["timer"] or self.prefs["scroll"])
        for i, overlay in enumerate(self.overlays):
            overlay.relative_position = self.prefs["xy"][i] if self.prefs.get("relative", [False, False])[i] else None
            overlay.configure(self.prefs)

    def entries(self):
        return {n.id: dict(name=n.character, form=n.form.strip("「」"), rank=n.rarity,
                           aliases=n.aliases, verified=n.name_confirmed,
                           icon=(base64.b64encode(self.catalog.official_icon(n).read_bytes()).decode()
                                 if n.reference['official_id'] in self.catalog.available else ''))
                for n in self.catalog.entries if re.fullmatch("[SA]-[A-Z0-9]+", n.id)}

    @pyqtSlot(result=str)
    def load(self):
        from src.maintenance import VERSION, REPOSITORY
        return json.dumps(dict(logo=base64.b64encode((UI/"logo.png").read_bytes()).decode(), version=VERSION, availableUpdate=self.options.tag(), ninjas=self.entries(), prefs=self.prefs, history=history(self.catalog)),
                          ensure_ascii=False)

    def blocked(self, s):
        return (self.error or self.catalog.load_error or
                (self.progress if self.task else "") or
                ("请先同步官网头像，再开启自动 Ban" if not self.catalog.complete else "") or
                ("请先结束采集" if s["recording"] else "") or
                ("等待加载校准" if self.runtime.calibration is None else "") or
                (self.hotkey.error or "等待注册 F8" if not self.hotkey.available else "") or
                self.plan.validate(self.catalog).replace("双击头像核对", "在忍者图鉴核对"))

    @pyqtSlot(str, str, result=str)
    def command(self, action, data):
        try:
            s = self.runtime.snapshot()
            if action == "ready":
                self.ready = True
                self.previous = None
            elif action == "previewBeep":
                from src.overlay import play_beep
                if not play_beep():
                    return "提示音播放失败，请检查系统播放设备"
            elif action == "manage":
                return self.options.open()
            elif action == "cancelUpdate":
                self.options.cancel_download()
            elif action == "downloadUpdate":
                self.options.download()
            elif action == "updates":
                if not self.checking:
                    self.options.check()
            elif action == "stop":
                self.runtime.stop()
                self.pending = False
            elif action == "notices":
                from src.maintenance import ROOT
                path = ROOT / "LICENSE"
                if not path.is_dir() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
                    return "未找到随程序附带的第三方声明"
            elif action == "folder":
                self.path.parent.mkdir(parents=True, exist_ok=True)
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.path.parent)))
            elif action == "resetpos" and not self.error:
                self.prefs.update(relative=[True,True], xy=[[8,16],[79,16]])
                atomic_json(self.path, self.prefs)
                self.apply()
            elif action == "save":
                p = json.loads(data)
                plan = validate(p, self.catalog)
                if self.error:
                    return self.error
                if (s["active"] or self.pending) and p["official"] != self.prefs["official"]:
                    return "请先停止自动 Ban 再修改识别模式"
                p["relative"] = [old or x != y for old,x,y in zip(self.prefs.get("relative", [False, False]), self.prefs["xy"], p["xy"])]
                if p != self.prefs:
                    atomic_json(self.path, p)
                    changed = plan != self.plan
                    self.prefs, self.plan = p, plan
                    self.apply()
                    if changed:
                        if s["active"] or self.pending:
                            self.runtime.change_plan(plan)
                        plan.save(self.path.parent)
            elif s["active"] or self.pending:
                return "请先停止自动 Ban"
            elif action == "start":
                reason = self.blocked(s)
                if reason or self.checking:
                    return reason or "自检中禁止游戏输入"
                self.pending = True
                self.pending_status = s["status"]
                self.runtime.arm(self.plan)
            elif action == "sync" and not self.task:
                if self.catalog.sync_error:
                    return self.catalog.sync_error
                if QMessageBox.question(self.parent(), "同步官网头像", "将访问腾讯官网并把缺少的忍者头像下载到本机，仅供本地识别。请确认符合官网使用条款。是否继续？", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                    return ""
                known = self.catalog.official_ids()
                self.progress = "正在同步官网"
                task = self.task = Future()

                def fetch():
                    try:
                        task.set_result(download(known, self.catalog.data_dir/"official",
                            known - self.catalog.available, lambda text: setattr(self,"progress",text)))
                    except Exception as exc:
                        task.set_exception(exc)

                threading.Thread(target=fetch, daemon=True).start()
            elif action == "name" and not self.task:
                if NameDialog(self.catalog, self.catalog.by_id[data], self.parent()).exec():
                    self.roster.emit(json.dumps(self.entries(), ensure_ascii=False))
            elif action == "record":
                self.runtime.toggle_recording()
            elif action == "frame":
                self.runtime.save_frame()
            self.poll()
            return ""
        except Exception as exc:
            logging.exception("客户端请求失败")
            return str(exc)

    def poll(self):
        if self.task and self.task.done():
            task, self.task = self.task, None
            try:
                added = self.catalog.install_official(task.result())
                self.roster.emit(json.dumps(self.entries(), ensure_ascii=False))
                self.message.emit(f"已更新 {len(added)} 名忍者" if added else "官网暂无新增 S / A 忍者")
            except Exception as exc:
                self.catalog.refresh_icons()
                self.roster.emit(json.dumps(self.entries(), ensure_ascii=False))
                self.message.emit(f"同步未完成。{exc}")
        s = self.runtime.snapshot()
        if s["active"] and not self.hotkey.available:
            self.runtime.stop("全局 F8 不可用")
        if s["active"] or (self.pending and s["status"] != self.pending_status):
            self.pending = False
        if not self.ready:
            return
        if s["last_report"] and s["last_report"] != self.last_report:
            self.last_report = s["last_report"]
            self.reports.emit(json.dumps(history(self.catalog)))
        f = self.runtime.latest
        state = dict(active=s["active"] or self.pending, recording=s["recording"], sync=bool(self.task),
                     status=s["status"], count=s["actual_count"], goal=len(s["effective_targets"]), selected=s["selected"],
                     deferred=s.get("plan_deferred", False),
                     error=self.blocked(s), connected=f is not None and time.monotonic()-f.timestamp < 1,
                     capture=s.get("capture_result",""))
        if state != self.previous:
            self.previous = state
            self.status.emit(json.dumps(state, ensure_ascii=False))


class BetaWindow(QMainWindow):
    def __init__(self, catalog, runtime, hotkey, overlays, enabled, checking=False):
        super().__init__()
        self.setWindowTitle("科学忍具 · v1.0.6")
        self.setWindowIcon(QIcon(str(UI / "ninju.ico")))
        self.setMinimumSize(900, 580)
        screen = self.screen().availableGeometry()
        self.resize(min(screen.width()-30, 1230), min(screen.height()-55, 822))
        view = self.view = QWebEngineView(self)
        self.setCentralWidget(view)
        page = LocalPage(view)
        view.setPage(page)
        page.setBackgroundColor(QColor("#16171c"))
        view.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        for attr in ("JavascriptCanOpenWindows", "LocalContentCanAccessRemoteUrls", "LocalContentCanAccessFileUrls"):
            view.settings().setAttribute(getattr(QWebEngineSettings.WebAttribute, attr), False)
        self.channel = QWebChannel(page)
        self.bridge = Bridge(self, catalog, runtime, hotkey, overlays, enabled, checking)
        self.channel.registerObject("client", self.bridge)
        page.setWebChannel(self.channel)
        page.renderProcessTerminated.connect(lambda *_: runtime.stop("界面异常，已停止"))
        def read(name):
            return (UI / name).read_text(encoding="utf8")
        html = read("layout.html").replace("<!--STYLE-->", read("style.css")).replace("<!--ART-->", read("landscape.svg"))
        html = html.split("<script>const {ninjas")[0].replace("script-src 'unsafe-inline'", "script-src 'unsafe-inline' qrc:")
        page.setHtml(html + '<script src="qrc:///qtwebchannel/qwebchannel.js"></script><script>' +
                     'new QWebChannel(qt.webChannelTransport, channel=>{const client=channel.objects.client;'
                     'client.load(raw=>{const data=JSON.parse(raw),initial=[];let ninjas=data.ninjas,records=data.history;'
                     + read("app.js") + '\n' + read("desktop.js") + '\n})})</script></body></html>')

    def closeEvent(self, event):
        self.bridge.runtime.stop("客户端已关闭")
        super().closeEvent(event)

