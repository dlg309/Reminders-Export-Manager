"""The extraction rules, including values that were once accepted although they were wrong."""
import random
import re

import pymupdf
import pytest
from conftest import ROOT, fake_result, filename, row, write_pdf

import split_pledges as engine
from splitter import sample, validate

TEXT = """Mr. Rowan K. Lubeck
Dear Mr. Lubeck,
Thank you. Your generous pledge of $50,000.00 to the Example Scholarship
TOTAL PLEDGED
$50,000.00
DI:20519766 CN:10005 AC:2396 PC:01 FN:90020
Mr. Rowan K. Lubeck
December 14, 2026
Date of Pledge
AMOUNT DUE
1/5/2023
$15,000.00"""


def test_reads_every_field():
    f = engine.extract(TEXT)
    assert (f["name"], f["di"], f["fn"], f["pledge_date"], f["pledged"], f["due"], f["letter_date"]) == (
        "Lubeck", "20519766", "90020", "1/5/2023", "50,000.00", "15,000.00", "December 14, 2026")


def test_older_letters_say_pledge_date():
    assert engine.extract(TEXT.replace("Date of Pledge\nAMOUNT DUE", "Pledge Date"))["pledge_date"] == "1/5/2023"
    assert engine.extract(TEXT.replace("Date of Pledge\nAMOUNT DUE", "Pledge Date"))["due"] == "15,000.00"


@pytest.mark.parametrize("greeting, slip, name", [
    ("Mr. Lubeck", "Mr. Rowan K. Lubeck", "Lubeck"),
    ("Mr. and Mrs. Lubeck", "Mr. and Mrs. Rowan Lubeck", "Lubeck"),
    ("Dr. Pemberton, Jr.", "Dr. Ellis Pemberton, Jr.", "Pemberton"),
    ("Friends at Horizon", "Horizon Example LLC", "Horizon Example LLC"),
    ("Rowan", "Mr. Rowan K. Lubeck, Sr.", "Lubeck"),
    ("Friends", "Example A/B Company", "Example AB Company"),
    ("Rowan", "Mr. Rowan K. Lubeck, Esq.", "Lubeck"),
    ("Rowan", "Dr. Rowan K. Lubeck, Jr., PhD", "Lubeck"),
    ("Mr. Lubeck IV", "Mr. Rowan K. Lubeck IV", "Lubeck"),
    ("Friends", "Dr. Avery Example Foundation", "Dr. Avery Example Foundation"),
    ("Mr. Lubeck and Ms. Carrow", "Mr. Rowan Lubeck and Ms. Quinn Carrow", "Lubeck and Carrow"),
])
def test_filename_rules(greeting, slip, name):
    assert engine.donor_name(greeting, slip) == name


def reads(**second):
    first = engine.extract(TEXT)
    return [first, {**first, **second}]


def test_matching_reads_have_no_problems():
    assert engine.compare(reads())[1] == []


@pytest.mark.parametrize("field, other", [("di", "20519768"), ("fn", "90021"), ("due", "16,000.00"), ("name", "Lubeek"), ("pledge_date", "1/6/2023")])
def test_any_disagreement_is_reported(field, other):
    problems = engine.compare(reads(**{field: other}))[1]
    assert any(f == field and "disagree" in p and other in p for f, p in problems)


def test_dates_with_the_same_digits_are_different():
    first = {**engine.extract(TEXT), "pledge_date": "1/12/2023"}
    assert engine.compare([first, {**first, "pledge_date": "11/2/2023"}])[1]
    assert not engine.compare([first, {**first, "pledge_date": "01/12/2023"}])[1]


def test_one_sided_reads_are_reported():
    assert ("di", "Only one read found the DI") in engine.compare(reads(di=None))[1]


@pytest.mark.parametrize("name, slip, same", [
    ("Lee", "Ms. Kaylee Smith", False), ("Lee", "Mr. Jordan Lee", True), ("Farnsworth", "Dr. Morgan E.Farnsworth", True), ("O'Brien", "Mr. Pat O Brien", True),
    ("Lubeck and Carrow", "Mr. Rowan Lubeck and Ms. Quinn Carrow", True), ("Lubeck and Carrow", "Mr. Rowan Lubeck", False), ("Núñez", "Ms. Avery Núñez", True), ("...", "Ms. Lee", False),
])
def test_names_are_compared_as_whole_words(name, slip, same):
    assert engine.names_match(name, slip) is same


@pytest.mark.parametrize("good, bad, field", [
    ("$15,000.00", "$15.000.00", "due"), ("$15,000.00", "$1,5000.00", "due"), ("$15,000.00", "$15,000.005", "due"), ("$15,000.00", "$15,000,00", "due"),
    ("1/5/2023", "111/5/2023", "pledge_date"), ("1/5/2023", "1/5/20234", "pledge_date"), ("1/5/2023", "1/5/202", "pledge_date"),
])
def test_malformed_values_are_missing_not_guessed(good, bad, field):
    assert engine.extract(TEXT.replace(good, bad))[field] is None


def test_a_second_payment_slip_is_reported():
    f = engine.extract(TEXT + "\nDI:20777777 CN:1 FN:90555\nMs. Quinn Carrow")
    assert any("more than one payment slip" in m and "20777777" in m for _, m in engine.compare([f, f])[1])
    f = engine.extract(TEXT + "\nDI:20519766 FN:90020")  # the same slip printed twice is fine
    assert engine.compare([f, f])[1] == []


def test_look_alike_characters_are_understood():
    odd = TEXT.replace("DI:", "DI：").replace("FN:", "FN：").replace("$15,000.00", "＄15，000.00")
    assert engine.extract(engine.clean(odd)) == engine.extract(TEXT)


NAMES = ["Ashford", "Lee", "O'Neill", "de la Cruz", "Featherstonehaugh-Cholmondeley", "Núñez", "McAllister", "Van Dyke", "Ng", "St. James"]


def random_letter(rng):
    last, title = rng.choice(NAMES), rng.choice(["Mr.", "Ms.", "Dr.", "Mrs.", "Prof.", "Mr. and Mrs."])
    pledged = rng.choice([500, 1000, 12500, 250000, 12500000]) + rng.choice([0, 0.25, 0.99])
    return row(last, slip=f"{title} Rowan {rng.choice('ABCD')}. {last}{rng.choice(['', '', ', Jr.', ' III', ', Esq.'])}", greet=f"{title} {last}", di=str(rng.randint(10**7, 10**8 - 1)),
               fn=str(rng.randint(10**4, 10**5 - 1)), date=f"{rng.randint(1, 12)}/{rng.randint(1, 28)}/{rng.randint(1990, 2025)}", pledged=pledged, due=round(pledged / rng.randint(1, 10), 2))


def page_text(r):
    with pymupdf.open() as doc:
        return engine.embedded_text(sample.draw(doc, r))


def judge(reads, r):
    """What the app would decide about these reads of one page."""
    fields = engine.compare(reads)[0]
    amounts = [v for v in (fields["pledged"], fields["pledged"], fields["due"]) if v]
    groups, _ = validate.group_pages([{**fake_result(r), **fields, "read_fields": reads, "read_amounts": [amounts] * len(reads)}])
    g = {**groups[0], "id": "x", "doc": 0, "where": "page 1", "edited": False, "reviewed": False, "content": None}
    g["final_name"] = validate.automatic_name(g)
    return validate.evaluate([g])[0]


def test_random_letters_are_read_exactly():
    rng = random.Random(1)
    for _ in range(400):
        r = random_letter(rng)
        fields = engine.extract(page_text(r))
        got = judge([fields, dict(fields)], r)
        assert got["status"] == validate.VERIFIED, got["problems"]
        assert (got["final_name"], got["due"], got["pledged"]) == (filename(r), f"{r['due']:,.2f}", f"{r['pledged']:,.2f}")


def test_random_misreads_are_never_verified_as_something_else():
    """Damage one of the two reads the way OCR does. The result may be flagged or still right, never wrong and Verified."""
    rng, caught = random.Random(2), 0
    texts = [(r, page_text(r)) for r in (random_letter(rng) for _ in range(100))]
    for n in range(12000):
        r, text = texts[n % 100]
        damaged = list(text)
        for _ in range(rng.randint(1, 4)):
            i = rng.choice([m.start() for m in re.finditer(r"[\d,./:$]|(?<=[a-z])[a-z]", text)])
            damaged[i] = rng.choice(["", " ", ".", ",", damaged[i] * 2, rng.choice("0123456789OISBl")])
        pair = [engine.extract(text), engine.extract("".join(damaged))]
        got = judge(pair if n % 2 else pair[::-1], r)
        if got["status"] == validate.VERIFIED:
            assert (got["final_name"], engine.amount(got["due"])) == (filename(r), r["due"])
        else:
            caught += 1
    assert caught > 1000


@pytest.mark.parametrize("shade", [0.0, 0.6, 0.8])
def test_faint_print_is_never_taken_for_a_blank_page(shade):
    with pymupdf.open() as doc:
        page = doc.new_page()
        assert engine.ink(page) == 0
        page.insert_text((50, 100), "Dear Ms. Lee,", fontsize=10, color=(shade,) * 3)
        assert engine.ink(sample.scan(doc)[0]) > 0


def test_command_line(tmp_path, capsys):
    out = tmp_path / "out"
    assert engine.main(str(write_pdf(tmp_path / "Letters.pdf", [row("Ashford")])), str(out)) is None
    assert [p.name for p in out.iterdir()] == [filename(row("Ashford")) + ".pdf"] and "1 verified" in capsys.readouterr().out
    assert "could not be found" in engine.main(str(tmp_path / "no.pdf"), str(out))


def test_the_engine_needs_nothing_from_the_app_to_load():
    assert not re.search(r"^(?:from|import) splitter", (ROOT / "split_pledges.py").read_text("utf-8"), re.M)


def test_blank_pages_are_recognised(tmp_path):
    doc = pymupdf.open()
    doc.new_page()
    doc.save(tmp_path / "blank.pdf")
    assert engine.read_page(0, str(tmp_path / "blank.pdf"))["blank"] == "Blank page"


def test_open_pdf_does_not_lock_the_file(tmp_path):
    path = tmp_path / "open.pdf"
    doc = pymupdf.open()
    doc.new_page()
    doc.save(path)
    engine.open_pdf(str(path))
    path.unlink()  # this failed on Windows before, which broke the Clear button
    assert not path.exists()
