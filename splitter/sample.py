"""Made-up reminders laid out like the real letters, for the built-in self-test and the automated tests."""
import pymupdf

KNOWN = {
    "slip": "Ms. Avery Q. Testwell", "greet": "Ms. Testwell", "di": "20300001", "fn": "30051", "date": "3/14/2024",
    "pledged": 25000.0, "due": 5000.0, "letter_date": "November 16, 2026",
}
KNOWN_FILENAME = "Testwell 20300001 3-14-2024 30051"


def money(amount):
    return f"${amount:,.2f}"


def draw(doc, r, greeting=True, slip=True, footer=None, slip_top=600, hide=()):
    """Add one letter-size page. r has the same keys as KNOWN; hide leaves out 'di', 'date', 'due' or 'pledged'."""
    page = doc.new_page(width=612, height=792)

    def t(x, y, text, size=10):
        page.insert_text((x, y), text, fontsize=size, fontname="helv")

    t(50, 45, "SAMPLE UNIVERSITY - SYNTHETIC TEST DATA", 14)
    if greeting:
        t(50, 130, r["slip"])
        t(50, 143, "100 Example Street")
        t(50, 156, "Testville, NJ 07000")
        t(50, 180, f"Dear {r['greet']},")
        t(420, 180, r.get("letter_date", KNOWN["letter_date"]))
        if "pledged" in hide:
            t(50, 200, "Thank you for your generous support of the Example Scholarship.")
        else:
            t(50, 200, f"Thank you for your support. Your generous pledge of {money(r['pledged'])} to the Example Scholarship")
        t(50, 214, "has helped us strengthen the experience for our hardworking students.")
        t(50, 330, "This letter is fictional and exists only to test the Reminder Splitter.")
    if slip:
        y = slip_top
        t(50, y, "Pledge Reminder", 14)
        t(50, y + 18, "TOTAL PLEDGED")
        t(50, y + 32, money(r["pledged"]))
        t(50, y + 60, "Example Scholarship")
        if "di" not in hide:
            t(50, y + 74, f"DI:{r['di']} CN:10001 AC:2196 PC:01 FN:{r['fn']}")
        t(50, y + 90, r["slip"])
        t(50, y + 104, "100 Example Street")
        if "date" not in hide:
            t(420, y + 18, "Date of Pledge")
            t(420, y + 50, r["date"], 11)
        if "due" not in hide:
            t(420, y + 32, "AMOUNT DUE")
            t(420, y + 68, money(r["due"]), 11)
    if footer:
        t(270, 770, footer)
    return page


def scan(source, dpi=170, quality=88):
    """The same pages as pictures only, the way a scanner produces them."""
    out = pymupdf.open()
    for page in source:
        picture = page.get_pixmap(dpi=dpi, colorspace="gray").tobytes("jpg", jpg_quality=quality)
        new = out.new_page(width=page.rect.width, height=page.rect.height)
        new.insert_image(new.rect, stream=picture)
    return out


def write_known_sample(path):
    """Page 1 has real text and page 2 is a scan of the same letter; both must read as KNOWN."""
    doc = pymupdf.open()
    draw(doc, KNOWN)
    doc.insert_pdf(scan(doc))
    doc.save(path)
