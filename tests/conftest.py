"""Shared helpers. Every donor in these tests is made up."""
import os
import sys
import time
from pathlib import Path

import pymupdf
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "packaging")]
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu --disable-gpu-compositing")

import split_pledges as engine  # noqa: E402
from splitter import sample  # noqa: E402
from splitter.batch import Batch  # noqa: E402
from splitter.workspace import Session  # noqa: E402


def pytest_configure(config):
    config.addinivalue_line("markers", "xdist_group(name): tests that must not run at the same time")


def pytest_collection_modifyitems(items):
    """With -n 2 --dist loadgroup, the files that read real pages take turns: each one already keeps the processor busy."""
    slow = {"test_reading", "test_batch", "test_word", "test_health"}
    for item in items:
        item.add_marker(pytest.mark.xdist_group("reads pages" if item.path.stem in slow else item.path.stem))


def row(last, n=0, **changes):
    """One made-up reminder."""
    r = {"slip": f"Mr. Rowan K. {last}", "greet": f"Mr. {last}", "di": str(20300000 + n), "fn": str(30050 + n), "date": f"{n % 12 + 1}/{n % 27 + 1}/2024",
         "pledged": 10000.0, "due": 2500.0, "letter_date": "November 16, 2026"}
    return {**r, **changes}


def filename(r):
    return f"{engine.donor_name(r['greet'], r['slip'])} {r['di']} {r['date'].replace('/', '-')} {r['fn']}"


def write_pdf(path, rows):
    with pymupdf.open() as doc:
        for r in rows:
            sample.draw(doc, r)
        doc.save(path)
    return path


def fake_result(r, page=0, **changes):
    """What the page reader returns for a cleanly read page, without running OCR."""
    fields = {"greeting": r["greet"], "name": engine.donor_name(r["greet"], r["slip"]), "slip_name": r["slip"], "di": r["di"], "fn": r["fn"],
              "pledge_date": r["date"], "letter_date": r["letter_date"], "pledged": f"{r['pledged']:,.2f}", "due": f"{r['due']:,.2f}", "several": None}
    fields.update({k: v for k, v in changes.items() if k in fields})
    amounts = [a for a in (fields["pledged"], fields["pledged"], fields["due"]) if a]
    result = {**fields, "blank": None, "how": "OCR twice", "content": f"content-{r['di']}-{r['fn']}-{r['date']}",
              "evidence": {"greeting": True, "slip": True, "page_marker": None, "words": 90}, "confidence": {"di": 0.99, "fn": 0.99},
              "read_fields": [dict(fields), dict(fields)], "read_amounts": [amounts, amounts]}
    result.update({k: v for k, v in changes.items() if k not in fields})
    return result


BLANK = {**engine.blank_result("Blank page"), "content": None}


@pytest.fixture(autouse=True)
def private_data(tmp_path, monkeypatch):
    monkeypatch.setenv("REMINDER_SPLITTER_DATA", str(tmp_path / "appdata"))
    return tmp_path / "appdata"


@pytest.fixture
def batch():
    session = Session()
    b = Batch(session)
    yield b
    b.close()
    session.close()


@pytest.fixture
def loaded(batch, tmp_path):
    """Fill a batch with already-read reminders so saving and the window can be tested without OCR."""
    def load(rows, name="Letters November 2026.pdf", results=None):
        path = write_pdf(tmp_path / name, rows)
        assert batch.add([path]) == []
        doc = batch.docs[-1]
        for page, result in enumerate(results or [fake_result(r) for r in rows]):
            batch._store((doc["id"], page), result)
        return doc
    batch.load = load
    return batch


def finish(batch, seconds=240):
    batch.process()
    batch.thread.join(seconds)
    assert batch.phase == "idle", f"not finished: {[(d['kind'], d['state']) for d in batch.docs]}, pages read: {[r is not None for r in batch.results.values()]}, after {time.monotonic() - batch.started:.0f}s"
    return batch.reminders()
