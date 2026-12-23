"""The real window and page, driven off-screen. Results are injected, so no OCR is needed."""
import json
import time

import pytest
from conftest import fake_result, filename, row, write_pdf
from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QDropEvent
from PySide6.QtWidgets import QApplication

from splitter import desktop

ROWS = [
    row("Zeller", 0, due=900.0, pledged=1000.0, date="3/5/2019"), row("Ashford", 1, due=1423476.25, pledged=3000000.0, date="12/20/2023"),
    row("Lubeck", 2, di="20519766", fn="90229", due=16000.0, pledged=150000.0, date="5/21/2026"), row("Lubeck", 3, di="20519766", fn="91523", due=2000.0, pledged=20000.0, date="4/30/2024"),
    row("x", 4, slip="Hollingsworth-Vandermeer Family Charitable Engineering Foundation", greet="Friends"), row("Merriman", 5),
]


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(app, private_data):
    w = desktop.Window(self_test=False)
    w.ask_before_closing = False
    w.resize(1600, 900)
    w.show()

    def pump(condition, seconds=20):
        end = time.monotonic() + seconds
        while not condition():
            assert time.monotonic() < end, "timed out"
            app.processEvents()
            time.sleep(0.005)

    def js(code):
        answer = []
        w.page.runJavaScript(f"JSON.stringify((() => {{ {code} }})() ?? null)", 0, answer.append)
        pump(lambda: answer)
        return json.loads(answer[0])

    def until(code, seconds=20):
        end = time.monotonic() + seconds
        while not js(f"return !!({code})"):
            assert time.monotonic() < end, f"timed out: {code}"

    w.js, w.until, w.pump = js, until, pump
    until("typeof state !== 'undefined' && state")
    yield w
    assert w.page.script_errors == []
    w.close()
    app.processEvents()


@pytest.fixture
def filled(window, tmp_path):
    path = write_pdf(tmp_path / "Letters.pdf", ROWS)
    batch = window.bridge.batch
    batch.add([path])
    results = [fake_result(r) for r in ROWS]
    results[5] = fake_result(ROWS[5], due="1.00")
    results[5]["read_fields"][1]["due"] = "7.00"  # the two reads disagree: must be flagged
    for page, result in enumerate(results):
        batch._store((0, page), result)
    window.until("document.querySelectorAll('#rows tr').length === 6 && !state.totals.unread")
    return window


def table(window):
    return window.js("return [...document.querySelectorAll('#rows tr')].map((tr) => [tr.dataset.id, tr.cells[1].textContent, tr.cells[2].textContent, tr.querySelector('.filename span').textContent])")


def test_table_shows_every_column_in_order(filled):
    assert filled.js("return [...document.querySelectorAll('#head th')].map((t) => t.textContent)") == [
        "Page", "Donor", "DI", "FN", "Pledge date", "Pledged", "Amount due", "New filename", "Status"]
    cells = filled.js("return [...document.querySelector('#rows tr:nth-child(2)').cells].map((c) => c.textContent.trim())")
    assert cells == ["02", ROWS[1]["slip"], ROWS[1]["di"], ROWS[1]["fn"], "Dec 20, 2023", "$3,000,000.00", "$1,423,476.25", filename(ROWS[1]) + ".pdf", "Verified"]


@pytest.mark.parametrize("key, field", [("due", "due"), ("pledged", "pledged"), ("di", "di"), ("fn", "fn"), ("donor", None), ("date", None), ("filename", None), ("status", None)])
def test_sorting_keeps_each_row_together(filled, key, field):
    for descending in (False, True):
        filled.js(f"document.querySelector('[data-key=\"{key}\"]').click()")
        shown = table(filled)
        assert len(shown) == 6
        for rid, donor, di, name in shown:
            truth = ROWS[int(rid.split("-")[1])]
            assert (donor, di) == (truth["slip"], truth["di"]) and name == filename(truth) + ".pdf"
        if field in ("due", "pledged"):
            values = [1.0 if rid == "0-5" and field == "due" else ROWS[int(rid.split("-")[1])][field] for rid, *_ in shown]
            assert values == sorted(values, reverse=descending)


def test_dates_sort_by_time_not_by_text(filled):
    filled.js("document.querySelector('[data-key=\"date\"]').click()")
    order = [rid for rid, *_ in table(filled)]
    assert order.index("0-0") < order.index("0-1") < order.index("0-3") < order.index("0-2")


def search(window, text):
    window.js(f"const s = document.querySelector('#search'); s.value = {json.dumps(text)}; s.dispatchEvent(new Event('input'))")
    return [rid for rid, *_ in table(window)]


def test_search_and_tabs(filled):
    assert search(filled, "lubeck") == ["0-2", "0-3"] and search(filled, ROWS[1]["di"]) == ["0-1"]
    assert search(filled, "91523") == ["0-3"] and search(filled, "5-21-2026") == ["0-2"] and search(filled, "nobody") == []
    assert filled.js("return document.querySelector('#shown').textContent") == "Showing 0 of 6 reminders"
    search(filled, "")
    assert filled.js("return [...document.querySelectorAll('[data-filter] span')].map((s) => s.textContent)") == ["6", "5", "1"]
    filled.js("document.querySelector('[data-filter=review]').click()")
    assert [rid for rid, *_ in table(filled)] == ["0-5"]
    assert "disagree on amount due" in filled.js("return document.querySelector('.why').textContent")


def edit(window, rid, text, key):
    window.js(f"document.querySelector('tr[data-id=\"{rid}\"] .filename').click()")
    window.js(f"const i = document.querySelector('.edit input'); i.value = {json.dumps(text)}; i.dispatchEvent(new KeyboardEvent('keydown', {{ key: '{key}', bubbles: true }}))")


def test_edit_survives_sorting_searching_and_filtering(filled):
    edit(filled, "0-3", "My own name", "Enter")
    filled.until("state.reminders[3].edited && !editing")
    filled.js("document.querySelector('[data-key=\"due\"]').click()")
    search(filled, "my own")
    assert [(r[0], r[1]) for r in table(filled)] == [("0-3", ROWS[3]["slip"])]
    search(filled, "")
    filled.js("document.querySelector('[data-filter=ready]').click()")
    assert {r[0]: r[3] for r in table(filled)}["0-3"].startswith("My own name.pdf")
    assert filled.bridge.batch.reminders()[3]["pages"] == [3]


def test_escape_cancels_and_bad_names_are_refused(filled):
    edit(filled, "0-0", "Never mind", "Escape")
    assert not filled.js("return !!editing") and not filled.bridge.batch.reminders()[0]["edited"]
    edit(filled, "0-0", "a/b", "Enter")
    filled.until("document.querySelector('.error')?.textContent.includes(\"can't contain\")")
    filled.js("document.querySelector('.edit input').dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))")
    assert not filled.bridge.batch.reminders()[0]["edited"]


def test_preview_shows_the_right_page_after_sorting(filled):
    filled.js("document.querySelector('[data-key=\"due\"]').click(); document.querySelector('[data-key=\"due\"]').click()")
    filled.js("document.querySelector('#rows tr td').click()")  # largest amount due first
    filled.until("document.querySelector('#paper img')?.src.startsWith('data:image/png')")
    shown = filled.js("return { page: document.querySelector('#paper img').dataset.page, title: document.querySelector('#pTitle').textContent, src: document.querySelector('#paper img').src }")
    assert shown["page"] == "1" and ROWS[1]["slip"] in shown["title"]
    assert shown["src"] == filled.bridge.do_page(0, 1, 1400)


@pytest.mark.parametrize("width, height", [(1920, 1080), (1680, 1050), (1536, 864), (1366, 768), (1280, 720), (1100, 700), (900, 600)])
def test_nothing_is_cut_off_at_any_window_size(filled, width, height):
    filled.resize(width, height)
    filled.until(f"innerWidth === {width} && innerHeight === {height}")
    found = filled.js("""
        const scroller = document.querySelector('.scroller'), rows = [...document.querySelectorAll('#rows tr')];
        const outside = [...document.querySelectorAll('header *, footer *, .overview *, .toolbar *, .footnote *')]
          .filter((e) => { const r = e.getBoundingClientRect(); return r.width && (r.right > innerWidth + 1 || r.left < -1); }).map((e) => e.id || e.className || e.tagName);
        const overlap = [...document.querySelectorAll('header .wrap, footer .wrap, .toolbar')].filter((box) => box.scrollWidth > box.clientWidth + 1).map((e) => e.className);
        const cut = [...document.querySelectorAll('#rows td')].filter((c) => c.scrollWidth > c.clientWidth + 1).map((c) => c.textContent);
        scroller.scrollTop = 1e6;
        const last = rows.at(-1).getBoundingClientRect().bottom, box = scroller.getBoundingClientRect();
        return { outside, overlap, cut, sideways: scroller.scrollWidth > scroller.clientWidth + 1, lastRowHidden: last > box.bottom + 1,
                 covered: box.bottom > document.querySelector('footer').getBoundingClientRect().top + 1, height: box.height };""")
    assert found.pop("height") > 120
    assert found.pop("sideways") == (width < 1150)  # the table itself scrolls sideways only in small windows
    assert found == {"outside": [], "overlap": [], "cut": [], "lastRowHidden": False, "covered": False}


def test_rows_name_their_document_when_there_are_several(filled, tmp_path):
    assert not filled.js("return document.querySelectorAll('.from').length")
    filled.bridge.batch.add([write_pdf(tmp_path / "Second.pdf", ROWS[:1])])
    filled.bridge.batch._store((1, 0), fake_result(ROWS[0]))
    filled.until("document.querySelectorAll('.from').length === 7")
    assert filled.js("return [...document.querySelectorAll('.from')].map((e) => e.textContent)") == ["Letters.pdf"] * 6 + ["Second.pdf"]


def test_names_cannot_inject_markup(window, tmp_path):
    r = row("Ashford", slip="Mr. <img src=x onerror=boom()> Ashford")
    window.bridge.batch.add([write_pdf(tmp_path / "x.pdf", [r])])
    window.bridge.batch._store((0, 0), fake_result(r))
    window.until("document.querySelectorAll('#rows tr').length === 1")
    assert window.js("return document.querySelectorAll('#rows img').length") == 0


def test_dropping_files_on_the_window(window, tmp_path):
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(write_pdf(tmp_path / "Dropped.pdf", ROWS[:2]))), QUrl.fromLocalFile(str(tmp_path / "bad.txt"))])
    event = QDropEvent(QPointF(200, 200), Qt.DropAction.CopyAction, data, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    window.view.dropEvent(event)
    window.until("state.documents.length === 1 && document.querySelector('#toasts').textContent.includes('bad.txt')")
    assert window.js("return document.querySelector('#primary').dataset.mode") == "process"


def test_the_page_cannot_reach_the_internet(window):
    window.js("window.reached = null; fetch('https://example.com/').then(() => (window.reached = true), () => (window.reached = false))")
    window.until("window.reached !== null")
    assert window.js("return window.reached") is False
    window.page.script_errors.clear()  # the refusal itself is reported in the console


def test_clear_then_close_leaves_nothing_behind(filled, private_data):
    filled.js("clearNow()")
    filled.until("!state.documents.length && !document.querySelector('#startView').hidden")
    assert not list((private_data / "work").rglob("*.pdf"))
    filled.close()
    assert list((private_data / "work").iterdir()) == []
