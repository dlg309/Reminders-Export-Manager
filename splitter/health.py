# cspell:words soffice onnx
"""Built-in self-tests: is every part of the app present and does it give the right answer on a known letter?"""
import shutil
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pymupdf

from . import convert, sample, validate, worker
from .workspace import PDF_LOCK, Session, describe_error, log, resource

REINSTALL = "Run the Reminder Splitter installer again to repair it."
CHECKS = [  # key, label, only in full diagnostics
    ("resources", "App files", False),
    ("storage", "Temporary storage", False),
    ("pdf", "PDF engine", False),
    ("ocr_files", "Offline OCR models", False),
    ("docx", "Word converter", False),
    ("known_text", "Reads a known PDF letter correctly", False),
    ("known_scan", "Reads a known scan correctly", False),
    ("catches_errors", "Flags a letter with mistakes", False),
    ("docx_convert", "Converts and reads a known Word letter", True),
]


def check_resources():
    missing = [f for f in ("splitter/ui/index.html", "splitter/assets/sample.docx", "splitter/assets/icon.ico") if not resource(f).is_file()]
    assert not missing, f"Missing: {', '.join(missing)}. {REINSTALL}"
    return "All present"


def check_storage(folder):
    probe = Path(folder) / "probe.bin"
    probe.write_bytes(b"0" * 1_000_000)
    assert probe.stat().st_size == 1_000_000
    probe.unlink()
    free = shutil.disk_usage(folder).free
    assert free > 500_000_000, f"Only {free / 1e6:,.0f} MB is free on this drive. Free up at least 500 MB."
    return f"{free / 1e9:,.0f} GB free"


def check_pdf(folder):
    path = Path(folder) / "known.pdf"
    with PDF_LOCK:
        sample.write_known_sample(path)
        with pymupdf.open(path) as doc:
            text, pages = doc[0].get_text(), len(doc)
    assert pages == 2 and "Testwell" in text, f"The PDF engine gave a wrong answer. {REINSTALL}"
    return f"PyMuPDF {pymupdf.__version__}"


def check_ocr_files():
    import rapidocr

    models = list((Path(rapidocr.__file__).parent / "models").glob("*.onnx"))
    kinds = {kind for kind in ("det", "rec") for m in models if f"_{kind}_" in m.name}
    assert kinds == {"det", "rec"}, f"The OCR models are missing. {REINSTALL}"
    return "Bundled, no internet needed"


def check_docx():
    assert convert.find_soffice(), f"The Word converter is missing, so .docx files can't be added. PDFs still work. {REINSTALL}"
    return "Available"


def judge(result):
    """Status and filename the app would give one page result."""
    groups, _ = validate.group_pages([result])
    r = {**groups[0], "id": "x", "where": "page 1", "doc": 0, "edited": False, "reviewed": False, "content": None}
    r["final_name"] = validate.automatic_name(r)
    return validate.evaluate([r])[0]


def expect_known(result, how):
    r = judge(result)
    k = sample.KNOWN
    want = {"di": k["di"], "fn": k["fn"], "pledge_date": k["date"], "pledged": f"{k['pledged']:,.2f}", "due": f"{k['due']:,.2f}"}
    wrong = [f for f, v in want.items() if r[f] != v]
    assert not wrong and r["final_name"] == sample.KNOWN_FILENAME, f"The known letter was misread ({', '.join(wrong) or 'name'}). Don't rely on results until this passes. {REINSTALL}"
    assert r["status"] == validate.VERIFIED, f"The known letter was read correctly but not verified. {REINSTALL}"
    return f"Every field correct ({how})"


def run(full=False, report=lambda results: None):
    """Run the checks one by one, calling report after each. Returns [{key, label, state, detail, ms}]."""
    results = [{"key": k, "label": label, "state": "waiting", "detail": "", "ms": 0} for k, label, extra in CHECKS if full or not extra]
    session = Session()  # its lock keeps a second window from tidying this folder away mid-test
    folder = session.folder
    pool = None

    def read(path, page):
        nonlocal pool
        pool = pool or ProcessPoolExecutor(1, initializer=worker.start)
        return pool.submit(worker.read, str(path), page).result(timeout=120)

    def wrong_letter():
        with PDF_LOCK:
            doc = pymupdf.open()
            sample.draw(doc, {**sample.KNOWN, "due": 90000.0, "date": "13/45/2024", "greet": "Mr. Otherperson"})
            doc.save(folder / "wrong.pdf")
        r = judge(read(folder / "wrong.pdf", 0))
        failed = {c["key"] for c in r["checks"] if not c["ok"]}
        assert r["status"] != validate.VERIFIED and {"name", "pledge_date", "due"} <= failed, f"A letter with mistakes was not flagged. Don't rely on results until this passes. {REINSTALL}"
        return "Wrong name, date and amount were all caught"

    def word_letter():
        copy = folder / "letter.docx"
        shutil.copy(resource("splitter/assets/sample.docx"), copy)
        return expect_known(read(convert.docx_to_pdf(copy, folder), 0), "from Word")

    steps = {
        "resources": check_resources, "storage": lambda: check_storage(folder), "pdf": lambda: check_pdf(folder),
        "ocr_files": check_ocr_files, "docx": check_docx,
        "known_text": lambda: expect_known(read(folder / "known.pdf", 0), "text and OCR agree"),
        "known_scan": lambda: expect_known(read(folder / "known.pdf", 1), "two OCR reads agree"),
        "catches_errors": wrong_letter, "docx_convert": word_letter,
    }
    try:
        for entry in results:
            entry["state"] = "running"
            report(results)
            start = time.perf_counter()
            try:
                entry["detail"], entry["state"] = steps[entry["key"]](), "ok"
            except AssertionError as e:
                entry["detail"], entry["state"] = str(e), "failed"
            except convert.ConversionError as e:
                entry["detail"], entry["state"] = str(e), "failed"
            except Exception as e:
                log.error("self-test %s failed: %s", entry["key"], describe_error(e))
                entry["detail"], entry["state"] = f"Stopped unexpectedly ({type(e).__name__}). {REINSTALL}", "failed"
            entry["ms"] = round((time.perf_counter() - start) * 1000)
            report(results)
    finally:
        if pool:
            pool.shutdown(wait=True, cancel_futures=True)
        session.close()
    log.info("self-test: %s", ", ".join(f"{r['key']}={r['state']}" for r in results))
    return results
