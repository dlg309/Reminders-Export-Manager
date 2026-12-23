"""Grouping pages into reminders, checking them and giving each a status. No OCR needed."""
import pytest
from conftest import BLANK, fake_result, row

from splitter import validate, worker
from splitter.validate import FAILED, MANUAL, REVIEW, VERIFIED


def evaluate(results, **flags):
    groups, skipped = validate.group_pages(results)
    rows = []
    for i, g in enumerate(groups):
        name = validate.automatic_name(g)
        content = "".join(str(results[p].get("content")) for p in g["pages"])
        rows.append({**g, "id": str(i), "doc": 0, "where": f"page {g['pages'][0] + 1}", "final_name": flags.get("names", {}).get(i, name),
                     "edited": i in flags.get("names", {}), "reviewed": i in flags.get("reviewed", ()), "content": content})
    return validate.evaluate(rows), skipped


def problems(result):
    return " ".join(evaluate([result])[0][0]["problems"])


def test_clean_reminder_is_verified():
    r = evaluate([fake_result(row("Ashford"))])[0][0]
    assert r["status"] == VERIFIED and not r["problems"]
    assert {c["key"] for c in r["checks"]} >= {"name", "di", "fn", "pledge_date", "pledged", "due", "filename", "source", "confidence", "agreement", "duplicate_name", "duplicate"}


@pytest.mark.parametrize("changes, words", [
    ({"di": "2030000"}, "7 digits"),
    ({"fn": "300500"}, "6 digits"),
    ({"date": "13/45/2024"}, "not a real date"),
    ({"date": "2/30/2024"}, "not a real date"),
    ({"date": "12/1/2026"}, "after the letter was written"),
    ({"pledged": 1000.0, "due": 4000.0}, "larger than the amount pledged"),
    ({"due": 0.0}, "Amount due is $0.00"),
    ({"greet": "Mr. Somebodyelse"}, "Greeting says Somebodyelse"),
])
def test_suspicious_values_need_review(changes, words):
    result = fake_result(row("Ashford", **changes))
    assert words in problems(result)
    assert evaluate([result])[0][0]["status"] == REVIEW


@pytest.mark.parametrize("field, words", [("di", "DI"), ("fn", "FN"), ("pledge_date", "pledge date"), ("pledged", "pledged amount"), ("due", "amount due")])
def test_missing_fields_need_review(field, words):
    result = fake_result(row("Ashford"), **{field: None})
    assert f"No read found the {words}" in problems(result)
    r = evaluate([result])[0][0]
    assert r["status"] == REVIEW
    if field in ("di", "fn", "pledge_date"):
        assert r["final_name"] == "Page_1_REVIEW"


def test_large_but_normal_amounts_are_not_suspicious():
    assert problems(fake_result(row("Ashford", pledged=12500000.0, due=2500000.0))) == ""
    assert problems(fake_result(row("Ashford", pledged=3500.0, due=3500.0))) == ""


def test_pledge_must_be_backed_by_the_slip():
    r = row("Ashford")
    odd = fake_result(r)
    odd["read_amounts"] = [["10,000.00", "70,000.00", "2,500.00"]] * 2
    assert "the slip doesn't show that amount" in problems(odd)


def test_low_confidence_needs_review():
    assert "Hard to read: DI (71%)" in problems(fake_result(row("Ashford"), confidence={"di": 0.71, "fn": 0.99}))


def test_unreadable_page_fails_with_its_reason():
    r = evaluate([worker.failed("This page could not be read (RuntimeError)")])[0][0]
    assert r["status"] == FAILED and "could not be read" in r["problems"][0]


def test_same_donor_with_different_funds_is_fine():
    rows, _ = evaluate([fake_result(row("Lubeck", di="20519766", fn=str(90229 + i))) for i in range(3)])
    assert [r["status"] for r in rows] == [VERIFIED] * 3


def test_duplicates_are_flagged_with_both_pages():
    rows, _ = evaluate([fake_result(row("Lubeck")), fake_result(row("Lubeck"))])
    assert all(r["status"] == REVIEW for r in rows)
    assert any("Exact copy of page 2" in p for p in rows[0]["problems"]) and any("Same filename as page 1" in p for p in rows[1]["problems"])


def test_review_and_edit_give_manually_reviewed():
    flagged = fake_result(row("Ashford", di="123"))
    assert evaluate([flagged], reviewed=[0])[0][0]["status"] == MANUAL
    assert evaluate([flagged], names={0: "Ashford 20300000 1-1-2024 30050"})[0][0]["status"] == MANUAL
    assert evaluate([flagged], reviewed=[0])[0][0]["found_status"] == REVIEW


def test_blank_pages_are_skipped_with_a_reason():
    rows, skipped = evaluate([fake_result(row("Ashford")), BLANK, fake_result(row("Bellamy", 1))])
    assert len(rows) == 2 and skipped == [{"page": 1, "reason": "Blank page"}]


def part(r, greeting, slip, marker=None):
    keep = {"greeting": r["greet"] if greeting else None, "name": None, "pledged": f"{r['pledged']:,.2f}" if greeting else None}
    if not slip:
        keep.update(slip_name=None, di=None, fn=None, pledge_date=None, due=None)
    result = fake_result(r, **keep)
    result["evidence"] = {"greeting": greeting, "slip": slip, "page_marker": marker, "words": 50}
    return result


def test_letter_and_slip_on_separate_pages_become_one_reminder():
    r = row("Ashford")
    rows, _ = evaluate([part(r, True, False), part(r, False, True), fake_result(row("Bellamy", 1))])
    assert [x["pages"] for x in rows] == [[0, 1], [2]]
    assert rows[0]["name"] == "Ashford" and rows[0]["status"] == VERIFIED and "same donor" in rows[0]["notes"][0]


def test_slip_for_another_donor_is_never_joined():
    rows, _ = evaluate([part(row("Ashford"), True, False), part(row("Bellamy", 1), False, True)])
    assert [x["pages"] for x in rows] == [[0], [1]] and all(x["status"] != VERIFIED for x in rows)


def test_page_marker_joins_a_continuation():
    first = fake_result(row("Ashford"))
    first["evidence"] = {**first["evidence"], "page_marker": [1, 2]}
    rows, _ = evaluate([first, part(row("Ashford"), False, False, [2, 2]), fake_result(row("Bellamy", 1))])
    assert [x["pages"] for x in rows] == [[0, 1], [2]] and rows[0]["status"] == VERIFIED


def test_another_donors_page_two_is_kept_out():
    """Marked 'page 2 of 2', but the payment slip on it belongs to someone else."""
    rows, _ = evaluate([fake_result(row("Ashford")), part(row("Bellamy", 1), False, True, [2, 2])])
    assert [x["pages"] for x in rows] == [[0], [1]]
    rows, _ = evaluate([part(row("Ashford"), True, False, [1, 2]), part(row("Bellamy", 1), False, True, [2, 2])])
    assert [x["pages"] for x in rows] == [[0], [1]]


def test_unidentified_page_stands_alone_as_failed():
    rows, _ = evaluate([fake_result(row("Ashford")), part(row("Ashford"), False, False)])
    assert [x["pages"] for x in rows] == [[0], [1]] and rows[1]["status"] == FAILED


def test_user_can_overrule_grouping():
    results = [fake_result(row("Ashford")), part(row("Ashford"), False, False)]
    assert [g["pages"] for g in validate.group_pages(results, joined={1})[0]] == [[0, 1]]
    r = row("Ashford")
    assert [g["pages"] for g in validate.group_pages([part(r, True, False), part(r, False, True)], separate={1})[0]] == [[0], [1]]


@pytest.mark.parametrize("name, ok", [("Lee 1 2 3", True), ("", False), ("a/b", False), ("con", False), ("CON.x", False), ("Lee.", False), ("Lee ", False), ("x" * 181, False), ("O'Neill-Ruiz, Jr 1", True), ("Zoë 1", True)])
def test_windows_filename_rules(name, ok):
    assert (validate.name_problem(name) is None) is ok
