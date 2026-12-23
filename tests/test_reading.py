"""Real reading of made-up pages: text, scans, bad scans, Word, blanks and multi-page letters."""
import random

import pymupdf
import pytest
from conftest import filename, finish, row

from splitter import sample
from splitter.batch import Batch
from splitter.validate import FAILED, REVIEW, VERIFIED
from splitter.workspace import Session


def bad_scan(source, dpi, quality, specks, tilt=0.0):
    random.seed(7)
    out = pymupdf.open()
    for page in source:
        for _ in range(specks):
            x, y = random.random() * 612, random.random() * 792
            page.draw_circle((x, y), random.random() * 1.3, color=(0, 0, 0), fill=(0, 0, 0))
        picture = page.get_pixmap(matrix=pymupdf.Matrix(dpi / 72, dpi / 72).prerotate(tilt), colorspace="gray").tobytes("jpg", jpg_quality=quality)
        new = out.new_page(width=612, height=792)
        new.insert_image(new.rect, stream=picture)
    return out


CASES = {
    "text": row("Ashford", 1), "scan": row("Bellamy", 2), "company": row("x", 3, slip="Hollingsworth-Vandermeer Family Engineering Foundation", greet="Friends"),
    "millions": row("Carrow", 4, pledged=12500000.0, due=2500000.0), "no_di": row("Dunmore", 5), "bad_date": row("Eastman", 6, date="13/45/2024"),
    "fund_a": row("Lubeck", 7, di="20519766", fn="90229"), "fund_b": row("Lubeck", 8, di="20519766", fn="91523"),
    "twin_a": row("Fairbanks", 9), "twin_b": row("Fairbanks", 9), "soft": row("Garrison", 10), "rough": row("Holloway", 11), "awful": row("Ingram", 12),
}


@pytest.fixture(scope="module")
def pages(tmp_path_factory):
    """One PDF with every kind of page, read once and checked by the tests below."""
    import os

    folder = tmp_path_factory.mktemp("reading")
    os.environ["REMINDER_SPLITTER_DATA"] = str(folder / "appdata")
    doc, where = pymupdf.open(), {}

    def put(name, source):
        where[name] = len(doc)
        doc.insert_pdf(source)

    def page(r, **options):
        single = pymupdf.open()
        sample.draw(single, r, **options)
        return single

    for name, r in CASES.items():
        single = page(r, hide=("di",) if name == "no_di" else ())
        put(name, single if name == "text" else {"soft": lambda: bad_scan(single, 110, 40, 60), "rough": lambda: bad_scan(single, 80, 25, 400, 0.6),
                                                 "awful": lambda: bad_scan(single, 45, 12, 1500, 1.2)}.get(name, lambda: sample.scan(single))())
    empty = pymupdf.open()
    empty.new_page()
    put("blank", empty)
    long = page(row("Jessop", 13), slip=False)
    sample.draw(long, row("Jessop", 13), greeting=False, slip_top=120)
    put("two_page", sample.scan(long))
    put("mystery", page(row("x"), greeting=False, slip=False, footer="Some enclosure"))
    path = folder / "Mixed November 2026.pdf"
    doc.save(path)

    session = Session()
    batch = Batch(session)
    assert batch.add([path]) == []
    finish(batch)
    found = {name: next((r for r in batch.reminders() if index in r["pages"]), None) for name, index in where.items()}
    yield batch, found, where
    batch.close()
    session.close()


@pytest.mark.parametrize("case", ["text", "scan", "company", "millions", "fund_a", "fund_b"])
def test_normal_pages_are_verified_and_named(pages, case):
    r = pages[1][case]
    assert r["status"] == VERIFIED, r["problems"]
    assert r["final_name"] == filename(CASES[case])


def test_nothing_verified_is_wrong(pages):
    """The rule that matters most, including on terrible scans."""
    for case, truth in CASES.items():
        r = pages[1][case]
        if r["status"] == VERIFIED:
            assert (r["di"], r["fn"], r["pledge_date"], r["due"], r["pledged"]) == (
                truth["di"], truth["fn"], truth["date"], f"{truth['due']:,.2f}", f"{truth['pledged']:,.2f}"), case
            assert r["final_name"] == filename(truth), case


def test_unreadable_scan_is_not_verified(pages):
    assert pages[1]["awful"]["status"] in (REVIEW, FAILED)


def test_missing_and_impossible_details_are_flagged(pages):
    assert pages[1]["no_di"]["status"] == REVIEW and any("DI" in p for p in pages[1]["no_di"]["problems"])
    assert pages[1]["bad_date"]["status"] == REVIEW and any("not a real date" in p for p in pages[1]["bad_date"]["problems"])


def test_same_page_twice_is_flagged(pages):
    for case in ("twin_a", "twin_b"):
        assert pages[1][case]["status"] == REVIEW and any("Same filename" in p for p in pages[1][case]["problems"])


def test_blank_multipage_and_unknown_pages(pages):
    batch, found, where = pages
    assert found["blank"] is None and [s["page"] for s in batch.skipped()] == [where["blank"]]
    assert found["two_page"]["pages"] == [where["two_page"], where["two_page"] + 1]
    assert found["two_page"]["final_name"] == filename(row("Jessop", 13))
    assert found["mystery"]["status"] == FAILED


def test_every_page_is_accounted_for(pages):
    t = pages[0].totals()
    assert t["missing"] == t["repeated"] == t["unread"] == 0
    assert t["pages"] == sum(len(r["pages"]) for r in pages[0].reminders()) + t["skipped"]
