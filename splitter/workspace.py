# cspell:words LOCALAPPDATA MEIPASS msvcrt
"""Where the app keeps things: bundled files, one preference file, a log without donor details,
and a private work folder that is emptied on exit and again at the next start if the app was killed."""
import json
import logging
import logging.handlers
import msvcrt
import os
import shutil
import sys
import threading
import time
import uuid
from pathlib import Path

from . import APP_NAME

STAGING_PREFIX = ".reminder-splitter-"
LOCK_NAME = "session.lock"
JOURNAL_NAME = "staging.json"
log = logging.getLogger("reminder_splitter")

# MuPDF allows one thread at a time. Never wait for another lock while holding this one.
PDF_LOCK = threading.RLock()


def data_dir():
    override = os.environ.get("REMINDER_SPLITTER_DATA")  # used by the automated tests
    return Path(override) if override else Path(os.environ["LOCALAPPDATA"]) / APP_NAME


def resource(*parts):
    """A file shipped with the app, both when run from source and when installed."""
    base = getattr(sys, "_MEIPASS", None) or Path(__file__).resolve().parent.parent
    return Path(base, *parts)


# ---------- log ----------

def start_log():
    folder = data_dir() / "logs"
    folder.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(folder / "app.log", maxBytes=500_000, backupCount=2, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.handlers[:] = [handler]
    log.setLevel(logging.INFO)
    log.propagate = False


def describe_error(error):
    """An error for the log: its type and place in the code. The message is left out because
    it can contain file paths, and those contain donor names."""
    place, tb = "", error.__traceback__
    while tb:
        place = f"{Path(tb.tb_frame.f_code.co_filename).name}:{tb.tb_lineno}"
        tb = tb.tb_next
    return f"{type(error).__name__} at {place or 'unknown'}"


# ---------- preferences ----------

DEFAULTS = {"destination": "", "batch_folder": True, "density": ""}


def load_settings():
    try:
        saved = json.loads((data_dir() / "settings.json").read_text("utf-8"))
        return {k: saved[k] if type(saved.get(k)) is type(v) else v for k, v in DEFAULTS.items()}
    except (OSError, ValueError, AttributeError):
        return dict(DEFAULTS)


def save_settings(settings):
    folder = data_dir()
    folder.mkdir(parents=True, exist_ok=True)
    temporary = folder / "settings.json.new"
    temporary.write_text(json.dumps({k: settings[k] for k in DEFAULTS}), "utf-8")
    os.replace(temporary, folder / "settings.json")


# ---------- work folder ----------

def lock_file(path):
    """Hold a lock that Windows releases by itself if this program dies. None if someone else holds it."""
    handle = open(path, "a+b")
    try:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        return handle
    except OSError:
        handle.close()
        return None


class Session:
    """A private folder for copies of the documents being worked on."""

    def __init__(self):
        self.folder = data_dir() / "work" / uuid.uuid4().hex[:12]
        self.folder.mkdir(parents=True)
        self._lock = lock_file(self.folder / LOCK_NAME)

    def note_staging(self, folder):
        """Remember an unfinished save, so the next start can tidy it if this one is killed."""
        journal = self.folder / JOURNAL_NAME
        if folder is None:
            journal.unlink(missing_ok=True)
        else:
            journal.write_text(json.dumps(str(folder)), "utf-8")

    def close(self):
        if self._lock:
            self._lock.close()
            self._lock = None
        shutil.rmtree(self.folder, ignore_errors=True)
        return not self.folder.exists()


def remove_staging(folder):
    """Delete an unfinished save. Only ever touches a folder this app created and named."""
    folder = Path(folder)
    if folder.name.startswith(STAGING_PREFIX):
        for _ in range(30):  # OneDrive or a virus scanner may hold a file for a moment
            shutil.rmtree(folder, ignore_errors=True)
            if not folder.exists():
                break
            time.sleep(0.1)


def recover():
    """Clean up after sessions that ended without closing. Returns how many were cleaned."""
    cleaned = 0
    work = data_dir() / "work"
    for folder in work.iterdir() if work.is_dir() else []:
        if not folder.is_dir():
            continue
        if not (folder / LOCK_NAME).exists() and time.time() - folder.stat().st_mtime < 60:
            continue  # another window is starting up and hasn't locked it yet
        lock = lock_file(folder / LOCK_NAME)
        if lock is None:
            continue  # another window is using it
        try:
            remove_staging(json.loads((folder / JOURNAL_NAME).read_text("utf-8")))
        except (OSError, ValueError, TypeError):
            pass
        lock.close()
        shutil.rmtree(folder, ignore_errors=True)
        cleaned += 1
    if cleaned:
        log.info("cleaned up %d unfinished session(s)", cleaned)
    return cleaned
