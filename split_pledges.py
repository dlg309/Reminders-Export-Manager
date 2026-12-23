# cspell:words rapidocr pixmap colorspace frombuffer txts essor erend NFKC
"""Finds the donor, IDs, date and amounts on a pledge reminder. The app uses this, and it also runs by itself:
python split_pledges.py "Reminders.pdf" ["output folder"]"""
import os
import re
import sys
import time
import unicodedata
from collections import Counter

import numpy as np
import pymupdf

# Used when the script is run without naming a file
INPUT_PDF = "ALL ODD December 2026 Reminders.pdf"
OUTPUT_FOLDER = "Extracted Reminders December 2026"
WORKERS = max(1, min(4, (os.cpu_count() or 2) // 2))

# Only these strips of the page are OCRed first (top, bottom as a share of page height)
GREETING_STRIP = (0.14, 0.28)
SLIP_STRIP = (0.74, 0.93)

TITLE = r"\b(?:Mrs?|Ms|Miss|Mx|Dr|Prof(?:essor)?|Rev(?:erend)?)\b[.,]?\s*(?:(?:and\b|&)\s*)?"
SUFFIX = r"(?:,?\s+(?:Jr|JR|Sr|SR|II|III|IV|V|Esq|ESQ|Ph\.?\s?D|M\.?D|J\.?D|Ed\.?D|D\.?D\.?S|CPA|P\.?E)\b\.?)+$"
ORGANIZATION = r"\b(?:Foundation|Fund|Trust|Association|Society|Institute|Company|Corporation|Corp|Inc|LLC|LLP|Ltd)\b"
MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
# Strict on purpose: a misread like $15.000.00, $1,5000.00 or 111/5/2023 must not pass as a smaller amount or another date
MONEY = r"\$\s*((?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2})(?![\d,]|\.\d)"
DATE = r"(?<![\d/])(\d{1,2})/(\d{1,2})/(\d{4})(?![\d/])"

PAGE_MARKER = re.compile(r"\bpage\s*(\d{1,2})\s*of\s*(\d{1,2})\b", re.I)
FAINT_INK = 0.003  # about two lines of print; below this a page with no readable words counts as blank

ocr = None
docs = {}  # PDFs already open in this process, by path


def open_pdf(path):
    """Open from memory, so the file on disk is never locked and can be deleted at any time."""
    if path not in docs:
        while len(docs) >= 4:
            docs.pop(next(iter(docs))).close()
        with open(path, "rb") as f:
            docs[path] = pymupdf.open(stream=f.read(), filetype="pdf")
    return docs[path]


def clean(text):
    """Ordinary characters for the look-alikes that PDFs and OCR produce, such as a full-width colon or a joined "fi"."""
    return unicodedata.normalize("NFKC", text).replace("\u2019", "'").replace("\u2018", "'")


def to_text(lines, width):
    """Join (x, y, text) lines, left half of the page first, then right half."""
    return "\n".join(t for _, _, t in sorted(lines, key=lambda l: (l[0] > width / 2, l[1])))


def embedded_text(page):
    lines = [
        (line["bbox"][0], line["bbox"][1], clean("".join(s["text"] for s in line["spans"])))
        for block in page.get_text("dict", flags=pymupdf.TEXT_PRESERVE_WHITESPACE)["blocks"]
        for line in block.get("lines", [])
    ]
    return to_text(lines, page.rect.width)


def ocr_lines(page, *strips, dpi=200):
    """OCR parts of a page. Returns [(x, y, text, score)] and the image width."""
    global ocr
    if ocr is None:  # load the OCR model only if a page needs it
        from rapidocr import RapidOCR

        threads = max(1, (os.cpu_count() or 2) // WORKERS)
        ocr = RapidOCR(params={"EngineConfig.onnxruntime.intra_op_num_threads": threads})

    r = page.rect
    images = []
    for top, bottom in strips:
        clip = pymupdf.Rect(r.x0, r.y0 + top * r.height, r.x1, r.y0 + bottom * r.height)
        pix = page.get_pixmap(dpi=dpi, clip=clip, colorspace="gray", alpha=False)
        images.append(np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride))
    image = np.vstack(images)

    result = ocr(image, use_cls=False)
    # RapidOCR's return type is a union of output classes; only the full one has boxes and txts
    boxes = getattr(result, "boxes", None)
    txts = getattr(result, "txts", None)
    if boxes is None or not txts:
        return [], image.shape[1]
    scores = getattr(result, "scores", None) or [1.0] * len(txts)
    lines = [(box[0][0], box[0][1], clean(text), float(score)) for box, text, score in zip(boxes, txts, scores, strict=True)]
    return lines, image.shape[1]


def file_name_for(greeting, slip_name):
    """Last name for people, full name for companies, never a title."""
    if not re.match(TITLE, greeting, re.I):
        # No title in the greeting ("Friends at Horizon Systems"), so use the slip's full name
        if not re.match(TITLE, slip_name, re.I) or re.search(ORGANIZATION, slip_name, re.I):
            return slip_name
        greeting = re.sub(SUFFIX, "", slip_name).split()[-1]
    return re.sub(SUFFIX, "", re.sub(TITLE, "", greeting, flags=re.I))


FILE_FIELDS = {"name": "name", "di": "DI", "fn": "FN", "pledge_date": "pledge date"}
EMPTY_FIELDS = ("greeting", "name", "slip_name", "di", "fn", "pledge_date", "letter_date", "pledged", "due", "several")
CHECKED_FIELDS = {**FILE_FIELDS, "due": "amount due"}  # two reads must agree on each of these


def donor_name(greeting, slip_name):
    """The name used in the filename, without characters Windows forbids."""
    if not (greeting and slip_name):
        return None
    return " ".join(re.sub(r'[\\/:*?"<>|\x00-\x1f]', "", file_name_for(greeting, slip_name)).split()).lstrip(" .,;:'-") or None


def extract(text):
    """Every field one read of a page can find; None for the ones it can't."""
    greeting = re.search(r"Dear\s+(.+?)[\s,.:;]*$", text, re.M)
    di = re.search(r"DI:\s*(\d+)", text)
    # Older letters print "Pledge Date", newer ones "Date of Pledge"
    date = re.search(rf"(?:Pledge Date|Date of Pledge)[\s\S]{{0,120}}?{DATE}", text)
    fn = re.search(r"FN:\s*(\d+)\s*\n\s*(.+)", text)
    letter_date = re.search(rf"({MONTHS})\s*(\d{{1,2}}),\s*(\d{{4}})", text)
    pledged = re.search(rf"pledge of\s*{MONEY}", text, re.I)
    # Some forms draw the "AMOUNT DUE" label as artwork, so also take the amount under the pledge date
    due = re.search(rf"AMOUNT DUE[^$]{{0,80}}{MONEY}", text) or re.search(
        rf"(?:Pledge Date|Date of Pledge)\s*\n\s*(?:{DATE})\s*\n\s*{MONEY}", text
    )
    ids = {label: dict.fromkeys(re.findall(rf"\b{label}:\s*(\d+)", text)) for label in ("DI", "FN")}
    return {
        "greeting": greeting[1].strip() if greeting else None,
        "name": donor_name(greeting and greeting[1], fn and fn[2].strip()),
        "slip_name": fn[2].strip() if fn else None,
        "di": di[1] if di else None,
        "fn": fn[1] if fn else None,
        "pledge_date": "/".join(date.groups()) if date else None,
        "letter_date": "{} {}, {}".format(*letter_date.groups()) if letter_date else None,
        "pledged": pledged[1] if pledged else None,
        "due": due.groups()[-1] if due else None,
        "several": "; ".join(f"{label} {', '.join(found)}" for label, found in ids.items() if len(found) > 1) or None,
    }


def same_key(value):
    """Ignore spacing, punctuation and capitals when comparing two reads."""
    return re.sub(r"[\W_]", "", value).lower()


def field_key(field, value):
    """What must be equal for two reads to agree. Slashes matter in a date: 1/12/2023 is not 11/2/2023."""
    if field.endswith("_date") and "/" in value:
        return "/".join(part.lstrip("0") for part in value.split("/"))
    return same_key(value)


def names_match(name, slip_name):
    """Is every surname in name a whole word of slip_name? Lee is not in Kaylee, but both of Smith and Jones can be."""
    surnames = [same_key(part) for part in re.split(r"\s(?:and|&)\s", name, flags=re.I)]

    def in_slip(surname):  # spacing and punctuation inside it don't matter: O'Brien is O Brien
        return re.search(r"(?<![^\W_])" + r"[\W_]*".join(surname) + r"(?![^\W_])", slip_name, re.I)

    return any(surnames) and all(in_slip(s) for s in surnames)


def amount(text):
    """'15,000.00' as a number, or None."""
    try:
        return float(text.replace(",", ""))
    except (AttributeError, ValueError):
        return None


def compare(reads):
    """Combine several reads of one page. Returns the fields and what needs a human look: [(field, message)]."""
    fields, issues = {}, []
    for field in reads[0]:
        found = [r[field] for r in reads if r[field]]
        keys = [field_key(field, v) for v in found]
        best = max(keys, key=keys.count, default=None)  # majority wins; a tie goes to the first read
        same = [v for v in found if field_key(field, v) == best]
        spellings = Counter("".join(v.split()) for v in same).most_common(2)  # they can still differ in punctuation
        fields[field] = max((v for v in same if "".join(v.split()) == spellings[0][0]), key=lambda v: v.count(" "), default=None)

        label = CHECKED_FIELDS.get(field)
        if not label:
            continue
        if len(set(keys)) > 1:
            others = sorted({v for v in found if field_key(field, v) != best})
            issues.append((field, f"Reads disagree on {label}: used {fields[field]}, also saw {', '.join(others)}"))
        elif not found:
            issues.append((field, f"No read found the {label}"))
        elif len(found) == 1:
            issues.append((field, f"Only one read found the {label}"))
        elif field == "name" and len(spellings) == 2 and spellings[0][1] == spellings[1][1]:
            issues.append((field, f"Reads disagree on punctuation in the name: {' or '.join(dict.fromkeys(same))}"))

    # The greeting and the payment slip are printed separately, so they should name the same donor
    if fields["name"] and fields["slip_name"] and not names_match(fields["name"], fields["slip_name"]):
        issues.append(("name", f"Greeting says {fields['name']} but the slip says {fields['slip_name']}"))
    if fields["several"]:
        issues.append(("di", f"There is more than one payment slip here ({fields['several']})"))
    due, pledged = amount(fields["due"]), amount(fields["pledged"])
    if due and pledged and due > pledged:
        issues.append(("due", "Amount due is larger than the amount pledged"))
    return fields, issues


def ink(page):
    """Share of the page that is printed on, however faint the print is. 0 means an evenly coloured page: truly blank."""
    pix = page.get_pixmap(dpi=50, colorspace="gray", alpha=False)
    shades = np.frombuffer(pix.samples, np.uint8)
    paper, darkest = float(np.median(shades)), float(shades.min())
    return float((shades < (paper + darkest) / 2).mean()) if paper - darkest >= 10 else 0.0


def field_confidence(field, value, reads):
    """The OCR engine's own certainty (0-1) about the line this value came from; best read wins."""
    key = field_key(field, value)
    scores = [
        score
        for read in reads
        if read["fields"][field] and field_key(field, read["fields"][field]) == key
        for _, _, text, score in read["lines"]
        if same_key(read["fields"][field]) in same_key(text)
    ]
    return round(max(scores), 3) if scores else None


def gather_evidence(reads):
    """Which parts of a reminder this page has, used to spot continuation pages."""
    texts = [read["text"] for read in reads]
    marker = next((m for m in (PAGE_MARKER.search(t) for t in texts) if m), None)
    return {
        "greeting": any(re.search(r"^\s*Dear\s", t, re.M) for t in texts),
        "slip": any(re.search(r"\b(?:DI|FN):\s*\d", t) for t in texts),
        "page_marker": [int(marker[1]), int(marker[2])] if marker else None,
        "words": max((len(re.findall(r"[A-Za-z]{2,}", t)) for t in texts), default=0),
    }


def read_page(i, path):
    """Read page i twice by different routes and compare; read the whole page too if they fall short."""
    page = open_pdf(path)[i]

    def from_text(text):
        return {"text": text, "fields": extract(text), "lines": [(0, 0, line, 1.0) for line in text.splitlines()]}

    def from_ocr(*strips, dpi=200):
        lines, width = ocr_lines(page, *strips, dpi=dpi)
        text = to_text([line[:3] for line in lines], width)
        return {"text": text, "fields": extract(text), "lines": lines}

    text = embedded_text(page)
    darkness = ink(page)
    if not text.strip() and not darkness:
        return blank_result("Blank page")

    if "DI:" in text:  # a page with real text: check it against OCR of the picture
        how = "Text + OCR"
        reads = [from_text(text), from_ocr(GREETING_STRIP, SLIP_STRIP)]
    else:  # a scan: OCR it at two sharpness levels
        how = "OCR twice"
        reads = [from_ocr(GREETING_STRIP, SLIP_STRIP, dpi=dpi) for dpi in (200, 300)]

    fields, issues = compare([read["fields"] for read in reads])
    if issues or not fields["pledged"]:
        reads.append(from_ocr((0, 1)))
        fields, issues = compare([read["fields"] for read in reads])
        how += " + full page"
        if any(message.startswith("Only one read") for _, message in issues):
            # An unusual layout that only the full-page read could follow: read it again to confirm
            reads.append(from_ocr((0, 1), dpi=300))
            fields, issues = compare([read["fields"] for read in reads])

    evidence = gather_evidence(reads)
    if not text.strip() and not evidence["words"] and darkness < FAINT_INK:
        return blank_result("Only specks or marks, no words")
    return {**fields, "blank": None, "how": how, "evidence": evidence,
            "confidence": {f: field_confidence(f, fields[f], reads) for f in (*CHECKED_FIELDS, "pledged") if fields[f]},
            "read_fields": [read["fields"] for read in reads],
            "read_amounts": [re.findall(MONEY, read["text"]) for read in reads]}


def empty_result(how, blank=None, error=None):
    """The result for a page with nothing to extract: blank says why it is skipped, error why it could not be read."""
    return {**dict.fromkeys(EMPTY_FIELDS), "blank": blank, "how": how, "error": error, "evidence": {}, "confidence": {}, "read_fields": [], "read_amounts": []}


def blank_result(reason):
    return empty_result("Blank page", blank=reason)


def main(pdf=INPUT_PDF, folder=OUTPUT_FOLDER):
    """Split one document from the command line, with the same checks and safe saving as the app."""
    from splitter.batch import Batch
    from splitter.saving import SaveError
    from splitter.workspace import Session

    session = Session()
    batch = Batch(session)
    try:
        for problem in batch.add([pdf]):
            return f"{problem['file']}: {problem['message']}"
        batch.process()
        while batch.phase != "idle":
            time.sleep(0.2)
        for d in batch.docs:
            if d["problem"]:
                return f"{d['name']}: {d['problem']}"
        report = batch.save(os.path.abspath(folder))
        for r in batch.reminders():
            print(f"{r['where']} -> {r['saved_as']}   [{r['status']}]")
            for problem in r["problems"]:
                print(f"    CHECK: {problem}")
        for s in batch.skipped():
            print(f"{s['where']} -> skipped: {s['reason']}")
        print(f"\n{report['saved_now']} of {report['expected']} files saved and checked in {report['folder']}")
        print(f"{report['verified']} verified, {report['review'] + report['failed']} to check by hand, {report['seconds']:.0f} seconds")
        return None if report["complete"] else "Some files could not be confirmed. Run it again."
    except SaveError as e:
        return str(e)
    finally:
        batch.close()
        session.close()


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
