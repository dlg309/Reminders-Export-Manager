"""Draws the app icon and builds the synthetic Word letter used by the self-test. Run once; the results are kept in splitter/assets."""
import io
import sys
from pathlib import Path

import pymupdf
from docx import Document
from docx.enum.text import WD_TAB_ALIGNMENT
from docx.shared import Inches, Pt

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from splitter import sample  # noqa: E402

ICON = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 39 39"><rect width="39" height="39" rx="9" fill="#2258d5"/>
<g transform="translate(6 6) scale(.84375)" fill="none" stroke="#fff" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round">
<path d="M11 4h13l4 4v15h-4M23 4v5h5M5 9h11l5 5v14H5zM16 9v6h5M9 19h8M9 23h5"/></g></svg>"""


def icon(path):
    """An .ico holding PNGs at every size Windows asks for."""
    drawing = pymupdf.open(stream=ICON.encode(), filetype="svg")
    images = []
    for size in (16, 24, 32, 48, 64, 128, 256):
        zoom = size / drawing[0].rect.width
        images.append((size, drawing[0].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=True).tobytes("png")))
    offset = 6 + 16 * len(images)
    header, body = (0).to_bytes(2, "little") + (1).to_bytes(2, "little") + len(images).to_bytes(2, "little"), b""
    for size, png in images:
        header += bytes([size % 256, size % 256, 0, 0]) + (1).to_bytes(2, "little") + (32).to_bytes(2, "little")
        header += len(png).to_bytes(4, "little") + (offset + len(body)).to_bytes(4, "little")
        body += png
    path.write_bytes(header + body)


def letter(document, r, last=True):
    """One reminder in Word: header picture, letter, then a two-column payment slip."""
    def line(text="", size=10, bold=False, after=0):
        p = document.add_paragraph()
        p.paragraph_format.space_after, p.paragraph_format.space_before = Pt(after), Pt(0)
        run = p.add_run(text)
        run.font.size, run.bold = Pt(size), bold
        return p

    line(r["slip"]); line("100 Example Street"); line("Testville, NJ 07000", after=12)
    p = line(f"Dear {r['greet']},\t{r.get('letter_date', sample.KNOWN['letter_date'])}", after=10)
    p.paragraph_format.tab_stops.add_tab_stop(Inches(6.5), WD_TAB_ALIGNMENT.RIGHT)
    line(f"Thank you for your support. Your generous pledge of {sample.money(r['pledged'])} to the Example Scholarship has helped us strengthen the experience for our hardworking students.", after=8)
    for _ in range(4):
        line("This letter is fictional and exists only to test the Reminder Splitter. It has enough text to fill a normal page so that the page break falls where it would in a real letter.", after=8)
    line("Pledge Reminder", 14, True, after=6)
    table = document.add_table(rows=1, cols=2)
    left, right = table.rows[0].cells
    def fill(cell, lines):
        for i, text in enumerate(lines):
            p = cell.paragraphs[0] if i == 0 else cell.add_paragraph()
            p.paragraph_format.space_after = Pt(0)
            p.add_run(text).font.size = Pt(10)
    fill(left, ["TOTAL PLEDGED", sample.money(r["pledged"]), "Example Scholarship", f"DI:{r['di']} CN:10001 AC:2196 PC:01 FN:{r['fn']}", r["slip"], "100 Example Street"])
    fill(right, ["Date of Pledge", "AMOUNT DUE", r["date"], sample.money(r["due"])])
    if not last:
        document.add_page_break()


def word_letters(path, rows, font="Calibri"):
    document = Document()
    document.styles["Normal"].font.name = font
    section = document.sections[0]
    section.left_margin = section.right_margin = Inches(1)
    picture = pymupdf.open(stream=ICON.encode(), filetype="svg")[0].get_pixmap(dpi=200).tobytes("png")
    header = section.header.paragraphs[0]
    header.add_run().add_picture(io.BytesIO(picture), height=Inches(0.4))
    header.add_run("  Sample University - synthetic test data")
    section.footer.paragraphs[0].text = "Example Foundation, 100 Example Street, Testville, NJ 07000"
    for n, r in enumerate(rows):
        letter(document, r, last=n == len(rows) - 1)
    document.save(path)


if __name__ == "__main__":
    assets = ROOT / "splitter" / "assets"
    assets.mkdir(exist_ok=True)
    icon(assets / "icon.ico")
    word_letters(assets / "sample.docx", [sample.KNOWN])
    print("icon.ico", (assets / "icon.ico").stat().st_size, "sample.docx", (assets / "sample.docx").stat().st_size)
