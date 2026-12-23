# cspell:words qrc qtwebchannel devtools
"""The Windows app: a Qt window showing splitter/ui/index.html, which talks to Python directly (no server, no port)."""
import base64
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import QFile, QIODevice, QObject, QStandardPaths, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineScript, QWebEngineSettings, QWebEngineUrlRequestInterceptor
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QFileDialog, QMainWindow, QMessageBox

from . import APP_NAME, VERSION, health
from .batch import Batch
from .convert import Cancelled
from .saving import SaveError, check_destination
from .workspace import Session, describe_error, load_settings, log, recover, resource, save_settings, start_log


class OfflineOnly(QWebEngineUrlRequestInterceptor):
    """The page may load the app's own files and nothing else."""

    def interceptRequest(self, info):
        if info.requestUrl().scheme() not in ("file", "data", "qrc", "blob", "devtools"):
            info.block(True)


class Page(QWebEnginePage):
    def __init__(self, profile, parent):
        super().__init__(profile, parent)
        self.script_errors = []

    def acceptNavigationRequest(self, url, kind, main_frame):
        return url.isLocalFile() and Path(url.toLocalFile()) == resource("splitter", "ui", "index.html")

    def javaScriptConsoleMessage(self, level, message, line, source):
        if level != QWebEnginePage.JavaScriptConsoleMessageLevel.InfoMessageLevel:
            self.script_errors.append(f"{message} (line {line})")
            log.error("page script problem at line %d", line)  # the text is left out: it could name a donor


class View(QWebEngineView):
    """Files are taken as they are dropped on the window, so the app gets their real paths."""

    def __init__(self, bridge, parent):
        super().__init__(parent)
        self.bridge = bridge

    @staticmethod
    def paths(event):
        return [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()] if event.mimeData().hasUrls() else []

    def dragEnterEvent(self, event):
        if self.paths(event):
            event.acceptProposedAction()
            self.bridge.dragging.emit(True)

    def dragMoveEvent(self, event):
        if self.paths(event):
            event.acceptProposedAction()

    def dragLeaveEvent(self, event):
        self.bridge.dragging.emit(False)

    def dropEvent(self, event):
        paths = self.paths(event)
        self.bridge.dragging.emit(False)
        if paths:
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            self.bridge.drop(paths)


class Bridge(QObject):
    """What the page can ask for. Slow requests run on helper threads and answer through a signal."""

    replied = Signal(int, str)
    updated = Signal(str)
    dragging = Signal(bool)
    notice = Signal(str)
    _dirty = Signal()

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.settings = load_settings()
        self.session = Session()
        self.batch = Batch(self.session, self._dirty.emit)
        self.helpers = ThreadPoolExecutor(4, thread_name_prefix="helper")
        self.health = {"results": [], "running": False, "full": False}
        self._sending = threading.Lock()
        self._timer = QTimer(self, singleShot=True, interval=150)
        self._timer.timeout.connect(lambda: self.helpers.submit(self._send))
        self._dirty.connect(self._schedule)
        self._clock = QTimer(self, interval=1000)
        self._clock.timeout.connect(lambda: self.batch.phase == "processing" and self._schedule())
        self._clock.start()

    # ---------- state ----------

    def _schedule(self):
        if not self._timer.isActive():
            self._timer.start()

    def _send(self):
        if self._sending.acquire(blocking=False):
            try:
                self.updated.emit(json.dumps(self.state()))
            except Exception as e:
                log.error("update failed: %s", describe_error(e))
            finally:
                self._sending.release()
        else:
            self._dirty.emit()  # one is on its way; send the newer state after it

    def parent_folder(self):
        documents = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
        return self.settings["destination"] or os.path.normpath(documents)

    def destination(self, month):
        parent = self.parent_folder()
        return os.path.join(parent, f"Extracted Reminders {month}".strip()) if self.settings["batch_folder"] else parent

    def state(self):
        snapshot = self.batch.snapshot()
        return {**snapshot, "version": VERSION, "health": self.health, "density": self.settings["density"],
                "destination": {"parent": self.parent_folder(), "batch_folder": self.settings["batch_folder"], "full": self.destination(snapshot["month"])}}

    # ---------- requests from the page ----------

    @Slot(int, str, str)
    def invoke(self, number, method, arguments):
        handler = getattr(self, f"do_{method}", None)
        on_window = method in ("browse", "choose_folder", "open_folder", "quit")
        run = lambda: self._answer(number, handler, arguments)
        # Windows dialogs must be opened from the window's own thread, after this call has returned
        QTimer.singleShot(0, run) if on_window else self.helpers.submit(run)

    def _answer(self, number, handler, arguments):
        try:
            if handler is None:
                raise SaveError("Unknown request.")
            reply = {"ok": handler(**json.loads(arguments))}
        except SaveError as e:
            reply = {"error": str(e)}
        except Cancelled:
            reply = {"cancelled": True}
        except Exception as e:
            log.error("request failed: %s", describe_error(e))
            reply = {"error": f"Something went wrong ({type(e).__name__}). Your original documents are not affected."}
        self.replied.emit(number, json.dumps(reply))

    def drop(self, paths):
        def add():
            for m in self.batch.add(paths):
                self.notice.emit(f"{m['file']}: {m['message']}")
        self.helpers.submit(add)

    def do_state(self):
        return self.state()

    def do_browse(self):
        paths, _ = QFileDialog.getOpenFileNames(self.window, "Add reminder documents", "", "Reminder documents (*.pdf *.docx);;All files (*)")
        if paths:
            self.drop(paths)
        return len(paths)

    def do_add(self, paths):
        return self.batch.add(paths)

    def do_remove(self, id):
        self.batch.remove(id)

    def do_process(self):
        return self.batch.process()

    def do_cancel(self):
        self.batch.cancel()

    def do_clear(self):
        self.batch.clear()

    def do_page(self, doc, page, width):
        return "data:image/png;base64," + base64.b64encode(self.batch.page_image(doc, page, width)).decode()

    def do_rename(self, id, name):
        self.batch.rename(id, name)

    def do_review(self, id, reviewed):
        self.batch.review(id, reviewed)

    def do_regroup(self, id, action, page=None):
        self.batch.regroup(id, action, page)

    def _remember(self, **changes):
        self.settings.update(changes)
        try:
            save_settings(self.settings)
        except OSError as e:
            log.warning("settings not saved: %s", describe_error(e))
        self._dirty.emit()

    def do_choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self.window, "Choose where to save the reminders", self.parent_folder())
        if folder:
            self._remember(destination=os.path.normpath(folder))
        return bool(folder)

    def do_batch_folder(self, on):
        self._remember(batch_folder=bool(on))

    def do_density(self, value):
        self._remember(density=value if value in ("", "compact", "roomy") else "")

    def do_check_save(self, which):
        """What a save would do, for the confirmation window."""
        folder = self.destination(self.batch.month())
        chosen = self.batch.choose(which)
        existing = {p.name.lower() for p in Path(folder).iterdir()} if Path(folder).is_dir() else set()
        return {"count": len(chosen), "folder": folder, "problems": check_destination(folder, sum(r["bytes"] for r in chosen)),
                "existing": sum(f"{r['final_name']}.pdf".lower() in existing for r in chosen), "again": sum(r["id"] in self.batch.saved for r in chosen)}

    def do_save(self, which):
        return self.batch.save(self.destination(self.batch.month()), which)

    def do_open_folder(self):
        folder = (self.batch.report or {}).get("folder") or self.destination(self.batch.month())
        if not Path(folder).is_dir():
            raise SaveError("That folder doesn't exist yet.")
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def do_diagnostics(self, full=True):
        if self.health["running"]:
            return
        self.health = {"results": [], "running": True, "full": full}

        def report(results):
            self.health = {"results": [dict(r) for r in results], "running": True, "full": full}
            self._dirty.emit()

        try:
            results = health.run(full, report)
        except Exception as e:
            log.error("self-test stopped: %s", describe_error(e))
            results = [{"key": "startup", "label": "Self-test", "state": "failed", "ms": 0, "detail": "The self-test could not start. Check that this drive has free space, then restart the app."}]
        self.health = {"results": results, "running": False, "full": full, "at": time.strftime("%H:%M")}
        self._dirty.emit()

    def do_quit(self):
        self.window.close()

    def shut_down(self):
        self._clock.stop()
        self.batch.close()
        self.helpers.shutdown(wait=False, cancel_futures=True)
        if not self.session.close():
            log.warning("work folder left for the next start to clean")


class Window(QMainWindow):
    def __init__(self, self_test=True):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon(str(resource("splitter", "assets", "icon.ico"))))
        self.setMinimumSize(900, 600)
        self.ask_before_closing = True
        self.bridge = Bridge(self)

        self.profile = QWebEngineProfile(self)  # no name: nothing is kept on disk
        self.blocker = OfflineOnly(self)
        self.profile.setUrlRequestInterceptor(self.blocker)
        channel_script = QFile(":/qtwebchannel/qwebchannel.js")
        channel_script.open(QIODevice.OpenModeFlag.ReadOnly)
        script = QWebEngineScript()
        script.setSourceCode(channel_script.readAll().toStdString())
        script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
        script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        self.profile.scripts().insert(script)

        self.view = View(self.bridge, self)
        self.page = Page(self.profile, self.view)
        self.channel = QWebChannel(self.page)
        self.channel.registerObject("bridge", self.bridge)
        self.page.setWebChannel(self.channel)
        self.page.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)
        self.view.setPage(self.page)
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.setCentralWidget(self.view)
        self.view.setUrl(QUrl.fromLocalFile(str(resource("splitter", "ui", "index.html"))))
        if self_test:
            QTimer.singleShot(1500, lambda: self.bridge.helpers.submit(self.bridge.do_diagnostics, False))

    def closeEvent(self, event):
        batch = self.bridge.batch
        unsaved = any(r["status"] and not r["saved_as"] for r in batch.reminders())
        if self.ask_before_closing and (batch.phase != "idle" or unsaved):
            question = "Files are still being saved. Stop and quit?" if batch.phase == "saving" else "Quit without saving these reminders?"
            if QMessageBox.question(self, APP_NAME, question, defaultButton=QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        self.hide()
        self.bridge.shut_down()
        self.view.setPage(None)  # type: ignore[arg-type]
        event.accept()


def main():
    start_log()
    log.info("start version=%s packaged=%s", VERSION, bool(getattr(sys, "frozen", False)))
    sys.excepthook = lambda kind, error, tb: log.error("unexpected: %s", describe_error(error))
    recover()
    try:  # its own taskbar button and icon
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ReminderSplitter.App")
    except (AttributeError, OSError):
        pass
    app = QApplication([sys.argv[0]])
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(VERSION)
    window = Window()
    screen = app.primaryScreen().availableGeometry()
    window.resize(min(1600, int(screen.width() * 0.92)), min(1000, int(screen.height() * 0.92)))
    window.move(screen.center() - window.rect().center())
    window.show()
    code = app.exec()
    log.info("stop")
    return code
