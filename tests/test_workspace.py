"""Privacy: what is kept on disk, what is logged, and tidying up after a crash."""
import json
import logging
import os
import subprocess
import sys

from conftest import ROOT, row

from splitter import workspace
from splitter.workspace import Session


def test_only_harmless_preferences_are_kept(private_data):
    workspace.save_settings({**workspace.DEFAULTS, "destination": "C:\\Out", "donor": "Ashford"})
    assert json.loads((private_data / "settings.json").read_text()) == {"destination": "C:\\Out", "batch_folder": True, "density": ""}
    (private_data / "settings.json").write_text('{"destination": 5, "batch_folder": "x"')
    assert workspace.load_settings() == workspace.DEFAULTS


def test_log_never_contains_donor_details(loaded, tmp_path, private_data):
    workspace.start_log()
    loaded.load([row("Secretname", 7)], name="Secretname letters.pdf")
    loaded.save(tmp_path / "out Secretname")
    try:
        open(tmp_path / "Secretname missing.pdf")
    except OSError as e:
        workspace.log.error("test: %s", workspace.describe_error(e))
    logging.shutdown()
    text = (private_data / "logs" / "app.log").read_text()
    assert "FileNotFoundError at test_workspace.py" in text and "saved: expected=1 verified=1" in text
    assert "Secretname" not in text and row("x", 7)["di"] not in text
    for handler in workspace.log.handlers:
        handler.close()


def test_recovery_after_the_app_is_killed(private_data, tmp_path):
    """A second program holds a session with a donor file and an unfinished save, then dies without cleaning up."""
    out = tmp_path / "destination"
    out.mkdir()
    (out / "finished.pdf").write_text("keep me")
    script = f"""
import sys, os; sys.path.insert(0, {str(ROOT)!r})
from pathlib import Path
from splitter.workspace import Session, STAGING_PREFIX
s = Session(); (s.folder / "document-0.pdf").write_text("donor")
staging = Path({str(out)!r}) / (STAGING_PREFIX + "abc"); staging.mkdir(); (staging / "0.pdf").write_text("half")
s.note_staging(staging); print("ready", flush=True); sys.stdin.read()"""
    other = subprocess.Popen([sys.executable, "-c", script], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert other.stdout.readline().strip() == "ready"
    mine = Session()
    assert workspace.recover() == 0, "a session that is still running must be left alone"
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(other.pid)], capture_output=True)  # /T: Python may run behind a launcher
    other.wait()
    assert workspace.recover() == 1
    assert [p.name for p in (private_data / "work").iterdir()] == [mine.folder.name]
    assert [p.name for p in out.iterdir()] == ["finished.pdf"]
    mine.close()


def test_recovery_only_deletes_folders_the_app_made(tmp_path):
    precious = tmp_path / "Documents"
    precious.mkdir()
    workspace.remove_staging(precious)
    assert precious.is_dir()


def test_a_window_that_is_just_starting_is_left_alone(private_data):
    starting = private_data / "work" / "abc"
    starting.mkdir(parents=True)
    assert workspace.recover() == 0 and starting.exists()
    os.utime(starting, (1, 1))
    assert workspace.recover() == 1 and not starting.exists()
