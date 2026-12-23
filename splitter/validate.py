"""Turn page results into reminders, then check each one and say exactly what is wrong."""
import re
from collections import defaultdict
from datetime import date, datetime
from itertools import chain, zip_longest

import split_pledges as engine

VERIFIED, REVIEW, FAILED, MANUAL = "Verified", "Needs Review", "Failed", "Manually Reviewed"
FIELDS = engine.EMPTY_FIELDS
# Every real reminder seen while building this (72 of them) has these lengths. Others are flagged, not rejected.
DI_DIGITS, FN_DIGITS = 8, 5
# Real letters scored 0.976 or better on every field
MIN_CONFIDENCE = 0.90
RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


# ---------- which pages belong together ----------

def last_name_matches(greeting, slip_name):
    name = engine.donor_name(greeting, slip_name)
    return bool(name) and engine.names_match(name, slip_name)


def belongs_to(previous, result):
    """Why this page continues the reminder before it, or None. Only positive evidence counts:
    a page we merely can't read must never be tucked into someone else's file."""
    if not previous:
        return None
    here, first, last = result["evidence"], previous[0]["evidence"], previous[-1]["evidence"]
    had_slip = any(p["evidence"].get("slip") for p in previous)
    if here.get("greeting") or (here.get("slip") and had_slip and result.get("di") not in {p.get("di") for p in previous}):
        return None  # a new letter, or somebody else's payment slip
    same_donor = last_name_matches(previous[0].get("greeting"), result.get("slip_name"))
    if here.get("slip") and not had_slip and result.get("slip_name") and previous[0].get("greeting") and not same_donor:
        return None
    marker, before = here.get("page_marker"), last.get("page_marker")
    if marker and 1 < marker[0] <= marker[1] and marker[0] == len(previous) + 1 and (before == [marker[0] - 1, marker[1]] or (not before and len(previous) == 1)):
        return f"it is marked page {marker[0]} of {marker[1]}"
    if first.get("greeting") and not had_slip and here.get("slip") and same_donor:
        return "its payment slip names the same donor as the letter before it"
    return None


def group_pages(results, joined=(), separate=()):
    """Split one document's page results into reminders and skipped pages.
    joined and separate are page numbers where the user overruled the automatic choice."""
    groups, skipped = [], []
    for page, result in enumerate(results):
        if result["blank"] and page not in joined:
            skipped.append({"page": page, "reason": result["blank"]})
            continue
        previous = groups[-1] if groups else None
        why = None
        if previous and page in joined:
            why = "you joined it"
        elif previous and page not in separate:
            why = belongs_to([results[p] for p in previous["pages"]], result)
        if previous and why:
            previous["pages"].append(page)
            previous["notes"].append(f"Page {page + 1} belongs to this reminder because {why}")
        else:
            groups.append({"pages": [page], "notes": []})
    for group in groups:
        group.update(combine([results[p] for p in group["pages"]]))
    return groups, skipped


def combine(pages):
    """One reminder's details from its pages, re-checked as a whole."""
    if len(pages) == 1:
        r = pages[0]
        return {**{f: r.get(f) for f in FIELDS}, "how": r["how"], "confidence": r["confidence"], "error": r.get("error"),
                "reads": r["read_fields"], "amounts": r["read_amounts"]}
    empty = dict.fromkeys(FIELDS)
    reads = []
    for parts in zip_longest(*(p["read_fields"] for p in pages), fillvalue=empty):
        read = {f: next((part[f] for part in parts if part.get(f)), None) for f in FIELDS}
        read["name"] = engine.donor_name(read["greeting"], read["slip_name"])
        reads.append(read)
    amounts = [[*chain(*parts)] for parts in zip_longest(*(p["read_amounts"] for p in pages), fillvalue=[])]
    fields = engine.compare(reads)[0] if reads else empty
    confidence = {}
    for p in pages:
        for field, score in p["confidence"].items():
            confidence.setdefault(field, score)
    return {**fields, "how": " / ".join(dict.fromkeys(p["how"] for p in pages)), "confidence": confidence,
            "error": next((p["error"] for p in pages if p.get("error")), None), "reads": reads, "amounts": amounts}


# ---------- names ----------

def automatic_name(reminder):
    """Name DI M-D-YYYY FN, or a placeholder when a part is missing."""
    if all(reminder.get(f) for f in engine.FILE_FIELDS):
        return f"{reminder['name']} {reminder['di']} {reminder['pledge_date'].replace('/', '-')} {reminder['fn']}"
    return f"Page_{reminder['pages'][0] + 1}_REVIEW"


def name_problem(name):
    """Why Windows would refuse this filename (given without .pdf), or None."""
    if not name.strip():
        return "Type a filename."
    if re.search(r'[\\/:*?"<>|\x00-\x1f]', name):
        return 'A filename can\'t contain \\ / : * ? " < > |'
    if name != name.strip() or name.endswith("."):
        return "A filename can't start or end with a space, or end with a period."
    if name.split(".")[0].strip().lower() in RESERVED:
        return f"Windows reserves the name {name.split('.')[0]}."
    if len(name) > 180:
        return "Keep the filename under 180 characters."
    return None


# ---------- checks ----------

def parse_date(text, form="%m/%d/%Y"):
    try:
        return datetime.strptime(text, form).date()
    except (TypeError, ValueError):
        return None


def check_reminder(r):
    """Every check that needs only this reminder. Returns [{key, label, ok, detail}]."""
    problems = defaultdict(list)
    for field, message in engine.compare(r["reads"])[1] if r["reads"] else ():
        problems[field].append(message)
    if not r["reads"]:
        problems["name"].append(r.get("error") or "This page could not be read")

    if r["name"]:
        if not re.search(r"[^\W\d_]{2}", r["name"]):
            problems["name"].append(f"\"{r['name']}\" doesn't look like a name")
    elif r["reads"] and not problems["name"]:
        problems["name"].append("No read found the name")
    for field, label, digits in (("di", "DI", DI_DIGITS), ("fn", "FN", FN_DIGITS)):
        if r[field] and len(r[field]) != digits:
            problems[field].append(f"{label} {r[field]} has {len(r[field])} digits; it normally has {digits}")

    if r["pledge_date"]:
        pledged_on, written = parse_date(r["pledge_date"]), parse_date(r["letter_date"], "%B %d, %Y")
        if not pledged_on:
            problems["pledge_date"].append(f"{r['pledge_date']} is not a real date")
        elif pledged_on.year < 1950:
            problems["pledge_date"].append(f"{r['pledge_date']} is unusually old")
        elif pledged_on > (written or date.today()):
            problems["pledge_date"].append(f"{r['pledge_date']} is after the letter was written" if written else f"{r['pledge_date']} is in the future")

    # The letter states the pledge once and the slip repeats it, so the two can confirm each other
    seen = [read["pledged"] for read in r["reads"] if read["pledged"]]
    on_slip = any(r["pledged"] and amounts.count(r["pledged"]) >= 2 for amounts in r["amounts"])
    if not seen:
        problems["pledged"].append("No read found the pledged amount")
    elif len({engine.amount(v) for v in seen}) > 1:
        problems["pledged"].append(f"Reads disagree on the pledged amount: {', '.join('$' + v for v in dict.fromkeys(seen))}")
    elif not on_slip and any(len(amounts) >= 3 for amounts in r["amounts"]):
        problems["pledged"].append(f"The letter says ${r['pledged']} was pledged, but the slip doesn't show that amount")
    elif len(seen) == 1 and not on_slip:
        problems["pledged"].append("Only one read found the pledged amount")
    for field, label in (("pledged", "Pledged amount"), ("due", "Amount due")):
        if r[field] and not engine.amount(r[field]):
            problems[field].append(f"{label} is ${r[field]}")

    disagreements = [m for messages in problems.values() for m in messages if m.startswith(("Reads disagree", "Only one read"))]
    confidence = min((c for c in r["confidence"].values() if c is not None), default=None)
    weak = [engine.CHECKED_FIELDS.get(f, "pledged amount") for f, c in r["confidence"].items() if c is not None and c < MIN_CONFIDENCE]

    def result(key, label, messages, good):
        return {"key": key, "label": label, "ok": not messages, "detail": "; ".join(messages) or good}

    return [
        result("name", "Donor name", problems["name"], r["slip_name"] or ""),
        result("di", "Donor ID", problems["di"], r["di"] or ""),
        result("fn", "Fund number", problems["fn"], r["fn"] or ""),
        result("pledge_date", "Pledge date", problems["pledge_date"], r["pledge_date"] or ""),
        result("pledged", "Pledged amount", problems["pledged"], f"${r['pledged']}"),
        result("due", "Amount due", problems["due"], f"${r['due']}"),
        result("agreement", "Separate reads agree", disagreements, f"{len(r['reads'])} reads matched ({r['how']})"),
        result("confidence", "Reading confidence", [f"Hard to read: {', '.join(weak)} ({confidence:.0%})"] if weak else
               [] if confidence is not None else ["No confidence score is available"], f"{confidence:.1%}" if confidence is not None else ""),
    ]


def evaluate(reminders):
    """Check every reminder on its own and against the rest of the batch, then classify it.
    Each needs: reads, amounts, fields, final_name, edited, reviewed, pages, doc, content."""
    by_name, by_pledge, by_content = defaultdict(list), defaultdict(list), defaultdict(list)
    for r in reminders:
        by_name[r["final_name"].lower()].append(r)
        if r["di"] and r["fn"] and r["pledge_date"]:
            by_pledge[(r["di"], r["fn"], r["pledge_date"])].append(r)
        if r.get("content"):
            by_content[r["content"]].append(r)

    def others(group, r):
        return ", ".join(o["where"] for o in group if o is not r)

    for r in reminders:
        checks = check_reminder(r)
        problem = name_problem(r["final_name"])
        same_name = by_name[r["final_name"].lower()]
        copies = by_content.get(r.get("content"), [])
        pledge = by_pledge.get((r["di"], r["fn"], r["pledge_date"]), [])
        naming = [problem] if problem else []
        if not r["edited"] and not all(r[f] for f in engine.FILE_FIELDS):
            naming.append("A temporary name is used because a detail is missing. Type the right name")
        duplicate = []
        if len(copies) > 1:
            duplicate.append(f"Exact copy of {others(copies, r)}")
        elif len(pledge) > 1:
            duplicate.append(f"Same donor, fund and pledge date as {others(pledge, r)}")
        checks += [
            {"key": "filename", "label": "Filename", "ok": not naming, "detail": "; ".join(naming) or "Valid on Windows"},
            {"key": "duplicate_name", "label": "Filename is unique", "ok": len(same_name) == 1,
             "detail": "No other reminder uses it" if len(same_name) == 1 else f"Same filename as {others(same_name, r)}; saving adds _2"},
            {"key": "duplicate", "label": "Not a repeat", "ok": not duplicate, "detail": "; ".join(duplicate) or "No matching reminder in this batch"},
            {"key": "source", "label": "Source page", "ok": True, "detail": r["where"]},
        ]
        r["checks"] = checks
        r["problems"] = [c["detail"] for c in checks if not c["ok"]]
        nothing_found = not any(r[f] for f in ("greeting", "slip_name", "di", "fn"))
        # What the data says, whatever the user has done since
        r["found_status"] = FAILED if r["error"] or nothing_found else REVIEW if r["problems"] else VERIFIED
        if not problem and (r["reviewed"] or (r["edited"] and r["found_status"] != VERIFIED and len(same_name) == 1)):
            r["status"] = MANUAL
        else:
            r["status"] = r["found_status"]
    return reminders
