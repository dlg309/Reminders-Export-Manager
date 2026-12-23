"""Documents in, cancelling, crashes and cleaning up."""
import json
import time

import pymupdf
from conftest import fake_result, filename, finish, row, write_pdf

from splitter import sample
from splitter.batch import Batch
from splitter.validate import VERIFIED
from splitter.workspace import Session


def scans(path, rows):
    doc = pymupdf.open()
    for r in rows:
        sample.draw(doc, r)
    sample.scan(doc).save(path)
    return path


def test_unusable_documents_are_kept_and_explained(batch, tmp_path):
    (tmp_path / "torn.pdf").write_bytes(b"%PDF-1.7 garbage")
    locked = pymupdf.open()
    locked.new_page()
    locked.save(tmp_path / "locked.pdf", encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="secret", owner_pw="secret")
    messages = batch.add([tmp_path / "torn.pdf", tmp_path / "locked.pdf", tmp_path / "notes.txt", tmp_path / "gone.pdf"])
    assert [d["state"] for d in batch.docs] == ["failed", "failed"]
    assert "damaged" in batch.docs[0]["problem"] and "password" in batch.docs[1]["problem"]
    assert {m["file"] for m in messages} == {"notes.txt", "gone.pdf"}
    assert batch.totals()["documents_failed"] == 2


def test_the_same_document_is_not_added_twice(batch, tmp_path):
    path = write_pdf(tmp_path / "a.pdf", [row("Ashford")])
    assert batch.add([path]) == []
    assert "already in the batch" in batch.add([path])[0]["message"]
    assert len(batch.docs) == 1


def test_cancel_keeps_finished_pages_and_carries_on_later(batch, tmp_path):
    rows = [row("Ashford", i) for i in range(8)]
    batch.add([scans(tmp_path / "many.pdf", rows)])
    batch.process()
    end = time.monotonic() + 60
    while batch.unread() > 7 and time.monotonic() < end:
        time.sleep(0.05)
    batch.cancel(wait_for_it=True)
    left = batch.unread()
    assert 0 < left <= 7 and batch.docs[0]["state"] == "stopped" and batch.totals()["missing"] == 0
    kept = {k: v for k, v in batch.results.items() if v}
    found = finish(batch)
    assert batch.unread() == 0 and all(batch.results[k] is v for k, v in kept.items()), "finished pages must not be read again"
    assert [r["final_name"] for r in found] == [filename(r) for r in rows]


def test_a_crashed_reader_loses_no_pages(batch, tmp_path):
    rows = [row("Bellamy", i) for i in range(5)]
    batch.add([scans(tmp_path / "crash.pdf", rows)])
    batch.process()
    end = time.monotonic() + 60
    while batch.unread() == 5 and time.monotonic() < end:
        time.sleep(0.05)
    next(iter(batch.pool._processes.values())).kill()
    batch.thread.join(100)
    assert [(r["final_name"], r["status"]) for r in batch.reminders()] == [(filename(r), VERIFIED) for r in rows]


def test_clear_while_reading_removes_every_copy(tmp_path):
    session = Session()
    batch = Batch(session)
    original = scans(tmp_path / "clear.pdf", [row("Carrow", i) for i in range(5)])
    before = original.read_bytes()
    batch.add([original])
    batch.process()
    end = time.monotonic() + 60
    while batch.unread() == 5 and time.monotonic() < end:
        time.sleep(0.05)
    batch.clear()
    assert batch.snapshot()["reminders"] == [] and batch.docs == []
    assert [p.name for p in session.folder.iterdir() if p.suffix in (".pdf", ".docx")] == []
    assert original.read_bytes() == before
    batch.close()
    assert session.close(), "the private work folder must be gone"


def test_edits_survive_and_follow_their_page(loaded):
    loaded.load([row("Ashford", i) for i in range(4)])
    loaded.rename("0-2", "Someone Else 1 2 3.pdf")
    r = loaded.reminders()[2]
    assert r["final_name"] == "Someone Else 1 2 3" and r["pages"] == [2] and r["edited"]
    loaded.rename("0-2", r["auto_name"])
    assert not loaded.reminders()[2]["edited"]


def test_snapshot_can_be_sent_to_the_page(loaded):
    loaded.load([row("Ashford")])
    state = json.loads(json.dumps(loaded.snapshot()))
    assert state["reminders"][0]["status"] == VERIFIED and state["month"] == "November 2026"


def test_join_and_separate(loaded):
    results = [fake_result(row("Ashford")), fake_result(row("Bellamy", 1)), fake_result(row("Carrow", 2))]
    loaded.load([row("Ashford"), row("Bellamy", 1), row("Carrow", 2)], results=results)
    loaded.regroup("0-1", "join")
    assert [r["pages"] for r in loaded.reminders()] == [[0, 1], [2]] and loaded.totals()["missing"] == 0
    loaded.regroup("0-0", "separate", 1)
    assert [r["pages"] for r in loaded.reminders()] == [[0], [1], [2]]
