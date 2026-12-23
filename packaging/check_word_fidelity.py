"""Compare the bundled converter with Microsoft Word on synthetic letters. Needs Word; a developer check, not part of the app.
Reports page counts, words that land on a different page, and how far words move on the page."""
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "packaging")]
from make_assets import word_letters  # noqa: E402
from splitter import convert, sample  # noqa: E402

FONTS = ("Calibri", "Times New Roman", "Arial", "Cambria")


def rows(n):
    return [{**sample.KNOWN, "slip": f"Mr. Rowan K. Lubeck{chr(97 + i)}", "greet": f"Mr. Lubeck{chr(97 + i)}", "di": str(20519766 + i), "fn": str(90229 + i)} for i in range(n)]


def with_word(documents):
    files = ",".join(f"'{d}'" for d in documents)
    script = f"""$w = New-Object -ComObject Word.Application; $w.Visible = $false; $w.DisplayAlerts = 0
try {{ foreach ($f in {files}) {{ $d = $w.Documents.Open($f, $false, $true); $d.ExportAsFixedFormat(($f -replace '\\.docx$','.word.pdf'), 17); $d.Close([ref]0) }} }} finally {{ $w.Quit([ref]0) }}"""
    subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True, timeout=120)


def words(pdf):
    with pymupdf.open(pdf) as doc:
        return [[(w[4], w[0], w[1]) for w in page.get_text("words")] for page in doc]


if __name__ == "__main__":
    work = Path(tempfile.mkdtemp())
    documents = []
    for font in FONTS:
        documents.append(work / f"{font.replace(' ', '')}.docx")
        word_letters(documents[-1], rows(5), font)
    with_word(documents)
    for d in documents:
        start = time.perf_counter()
        ours = words(convert.docx_to_pdf(d, work))
        seconds = time.perf_counter() - start
        theirs = words(d.with_suffix(".word.pdf"))
        same_words = [[w[0] for w in p] for p in ours] == [[w[0] for w in p] for p in theirs]
        moves = sorted(max(abs(a[1] - b[1]), abs(a[2] - b[2])) for p, q in zip(ours, theirs) for a, b in zip(p, q) if a[0] == b[0])
        print(f"{d.stem}: pages {len(ours)} vs Word {len(theirs)}; same words on every page: {same_words}; "
              f"typical shift {moves[len(moves) // 2]:.1f} pt, largest {moves[-1]:.1f} pt; {seconds:.1f}s", flush=True)
