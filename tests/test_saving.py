"""Saving: checked files only, nothing overwritten, nothing half-finished."""
import os
import shutil
import subprocess
from collections import namedtuple
from pathlib import Path

import pymupdf
import pytest
from conftest import fake_result, filename, row

from splitter import saving
from splitter.convert import Cancelled
from splitter.saving import SaveError
from splitter.workspace import STAGING_PREFIX

ROWS = [row(name, i) for i, name in enumerate(("Ashford", "Bellamy", "Carrow", "Dunmore"))]


def names(folder):
    return sorted(p.name for p in Path(folder).iterdir())


def test_each_file_holds_its_own_page(loaded, tmp_path):
    loaded.load(ROWS)
    report = loaded.save(tmp_path / "out")
    assert report["complete"] and report["saved_now"] == report["expected"] == 4 and report["missing"] == 0
    assert names(tmp_path / "out") == sorted(filename(r) + ".pdf" for r in ROWS)
    for r in ROWS:
        with pymupdf.open(tmp_path / "out" / f"{filename(r)}.pdf") as doc:
            assert len(doc) == 1 and f"DI:{r['di']}" in doc[0].get_text()


def test_edited_name_is_saved_with_the_right_page(loaded, tmp_path):
    loaded.load(ROWS)
    loaded.rename("0-2", "Changed Name")
    loaded.save(tmp_path / "out")
    with pymupdf.open(tmp_path / "out" / "Changed Name.pdf") as doc:
        assert f"DI:{ROWS[2]['di']}" in doc[0].get_text()


def test_existing_files_are_never_replaced(loaded, tmp_path):
    loaded.load(ROWS)
    out = tmp_path / "out"
    out.mkdir()
    (out / f"{filename(ROWS[0])}.PDF").write_text("mine")
    report = loaded.save(out)
    assert (out / f"{filename(ROWS[0])}.PDF").read_text() == "mine"
    assert report["conflicts"] == [{"wanted": f"{filename(ROWS[0])}.pdf", "saved_as": f"{filename(ROWS[0])}_2.pdf"}]
    assert len(names(out)) == 5


def test_duplicate_names_in_a_batch_are_both_saved(loaded, tmp_path):
    loaded.load([ROWS[0], ROWS[0]], results=[fake_result(ROWS[0]), fake_result(ROWS[0])])
    loaded.save(tmp_path / "out")
    assert names(tmp_path / "out") == [f"{filename(ROWS[0])}.pdf", f"{filename(ROWS[0])}_2.pdf"]


def test_flagged_reminders_are_only_left_out_when_asked(loaded, tmp_path):
    results = [fake_result(r) for r in ROWS]
    results[1] = fake_result(ROWS[1], di=None)
    loaded.load(ROWS, results=results)
    report = loaded.save(tmp_path / "ready", "ready")
    assert report["saved_now"] == 3 and [x["where"] for x in report["left_out"]] == ["page 2"]
    report = loaded.save(tmp_path / "rest", "all")  # only what is not saved yet
    assert names(tmp_path / "rest") == ["Page_2_REVIEW.pdf"] and report["left_out"] == []


def test_unread_pages_block_saving(loaded, tmp_path):
    doc = loaded.load(ROWS)
    loaded.results[(doc["id"], 3)] = None
    loaded._touch()
    with pytest.raises(SaveError, match="not been read"):
        loaded.save(tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_cancelling_leaves_the_folder_untouched(loaded, tmp_path):
    loaded.load(ROWS)
    out = tmp_path / "out"
    out.mkdir()
    (out / "keep.txt").write_text("mine")
    loaded.changed = lambda: loaded.save_progress and loaded.save_progress["done"] == 2 and loaded.stop.set()
    with pytest.raises(Cancelled):
        loaded.save(out)
    assert names(out) == ["keep.txt"] and loaded.phase == "idle"


def test_damaged_output_is_caught_before_anything_is_saved(loaded, tmp_path, monkeypatch):
    loaded.load(ROWS)
    real = pymupdf.Document.insert_pdf
    monkeypatch.setattr(pymupdf.Document, "insert_pdf", lambda self, src, from_page, to_page, **k: real(self, src, from_page=0, to_page=0, **k))
    with pytest.raises(SaveError, match="doesn't match the source page"):
        loaded.save(tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_a_file_changed_after_saving_is_not_reported_as_good(loaded, tmp_path, monkeypatch):
    loaded.load(ROWS)
    real = os.rename

    def meddle(a, b):
        real(a, b)
        if "Bellamy" in str(b):
            Path(b).write_bytes(b"broken")
    monkeypatch.setattr(saving.os, "rename", meddle)
    report = loaded.save(tmp_path / "out")
    assert not report["complete"] and report["saved_now"] == 3 and "Bellamy" in report["unverified_files"][0]


def test_a_file_held_for_a_moment_does_not_stop_the_save(loaded, tmp_path, monkeypatch):
    """OneDrive and virus scanners do this to new files."""
    loaded.load(ROWS)
    real, refused = os.rename, []

    def busy(a, b):
        if len(refused) < 3:
            refused.append(b)
            raise PermissionError(13, "in use")
        real(a, b)
    monkeypatch.setattr(saving.os, "rename", busy)
    assert loaded.save(tmp_path / "out")["complete"] and len(refused) == 3


def test_a_save_that_fails_halfway_is_undone(loaded, tmp_path, monkeypatch):
    loaded.load(ROWS)
    out, real = tmp_path / "out", os.rename

    def full(a, b):
        if "Carrow" in str(b):
            raise OSError(28, "No space left on device")
        real(a, b)
    monkeypatch.setattr(saving.os, "rename", full)
    with pytest.raises(SaveError, match="Nothing was saved"):
        loaded.save(out)
    assert not out.exists() and not loaded.saved
    monkeypatch.setattr(saving.os, "rename", real)
    assert loaded.save(out)["complete"] and names(out) == sorted(filename(r) + ".pdf" for r in ROWS)  # no _2 copies


def test_nothing_can_be_added_during_a_save(loaded, tmp_path):
    loaded.load(ROWS)
    loaded.phase = "saving"
    assert "saving has finished" in loaded.add([tmp_path / "Letters November 2026.pdf"])[0]["message"]
    loaded.phase = "idle"


def test_destination_problems_are_explained(tmp_path, monkeypatch):
    (tmp_path / "file").write_text("x")
    assert "not a folder" in saving.check_destination(tmp_path / "file")[0]
    assert "Choose a destination" in saving.check_destination("")[0]
    free_letter = next(c for c in "QRSTUVWXYZ" if not Path(f"{c}:/").exists())
    assert "not available" in saving.check_destination(f"{free_letter}:/Reminders")[0]
    assert saving.check_destination(tmp_path / "new" / "folder") == [] and not (tmp_path / "new").exists()
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(shutil, "disk_usage", lambda p: usage(1, 1, 1000))
    assert "Not enough space" in saving.check_destination(tmp_path)[0]


def test_folder_without_permission(loaded, tmp_path):
    loaded.load(ROWS)
    out = tmp_path / "locked"
    out.mkdir()
    user = f"{os.environ['USERDOMAIN']}\\{os.environ['USERNAME']}"
    # Deny only creating files and folders. (W) also denies Synchronize, which stops Windows listing the folder.
    subprocess.run(["icacls", str(out), "/deny", f"{user}:(WD,AD)"], check=True, capture_output=True)
    try:
        with pytest.raises(SaveError, match="permission"):
            loaded.save(out)
        assert names(out) == []
    finally:
        subprocess.run(["icacls", str(out), "/remove:d", user], check=True, capture_output=True)


def test_path_too_long_for_windows(loaded, tmp_path):
    loaded.load(ROWS)
    loaded.rename("0-0", "x" * 170)
    deep = tmp_path / ("d" * 60)
    with pytest.raises(SaveError, match="too long"):
        loaded.save(deep)
    assert not deep.exists()


def test_no_unfinished_folder_is_left(loaded, tmp_path):
    loaded.load(ROWS)
    loaded.save(tmp_path / "out")
    assert not [n for n in names(tmp_path / "out") if n.startswith(STAGING_PREFIX)]


def test_report_adds_up(loaded, tmp_path):
    loaded.load(ROWS)
    r = loaded.save(tmp_path / "out")
    assert (r["documents"], r["pages"], r["reminders"], r["extracted"], r["verified"], r["review"], r["failed"]) == (1, 4, 4, 4, 4, 0, 0)
    assert r["pledged"] == 40000 and r["due"] == 10000 and r["originals_changed"] == r["originals_moved"] == 0
