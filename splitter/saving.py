"""Save reminders so that a file only appears in the destination once it has been reopened and checked."""
import hashlib
import os
import shutil
import time
import uuid
from pathlib import Path

import pymupdf

from .convert import Cancelled
from .validate import name_problem
from .workspace import PDF_LOCK, STAGING_PREFIX, remove_staging

SPARE_BYTES = 50_000_000


class SaveError(Exception):
    """A problem worth showing to the user as it is."""


def patiently(action, *args, seconds=5):
    """OneDrive and virus scanners hold a new file for a moment. Try again instead of giving up."""
    end = time.monotonic() + seconds
    while True:
        try:
            return action(*args)
        except PermissionError:
            if time.monotonic() > end:
                raise
            time.sleep(0.1)


def nearest_existing(folder):
    folder = Path(folder)
    while not folder.exists() and folder != folder.parent:
        folder = folder.parent
    return folder


def check_destination(folder, bytes_needed=0):
    """Problems that would stop a save. Creates nothing except a test file it removes again."""
    folder = Path(folder)
    if not str(folder).strip() or not folder.is_absolute():
        return ["Choose a destination folder."]
    if folder.exists() and not folder.is_dir():
        return ["The destination is a file, not a folder. Choose a folder."]
    base = nearest_existing(folder)
    if not base.is_dir():
        return [f"The drive or folder {folder.anchor or folder} is not available. Reconnect it or choose another folder."]
    probe = base / f"{STAGING_PREFIX}{uuid.uuid4().hex[:8]}.test"
    try:
        with open(probe, "xb") as f:
            f.write(b"test")
        patiently(probe.unlink)
    except OSError:
        return ["You don't have permission to save in this folder. Choose another folder."]
    free = shutil.disk_usage(base).free
    if free < bytes_needed + SPARE_BYTES:
        return [f"Not enough space: about {(bytes_needed + SPARE_BYTES) / 1e6:,.0f} MB is needed and {free / 1e6:,.0f} MB is free."]
    return []


def plan_names(reminders, folder):
    """Final filename for each reminder. A name already taken, in the folder or the batch, gets _2, _3 and so on."""
    folder = Path(folder)
    taken = {p.name.lower() for p in folder.iterdir()} if folder.is_dir() else set()
    plan, conflicts = {}, []
    for r in reminders:
        base, counter = r["final_name"], 2
        problem = name_problem(base)
        if problem:
            raise SaveError(f"{r['where']}: {problem}")
        name = f"{base}.pdf"
        while name.lower() in taken:
            name = f"{base}_{counter}.pdf"
            counter += 1
        if len(str(folder / name)) >= 260:
            raise SaveError(f"{r['where']}: the folder path and filename are too long for Windows. Choose a shorter folder or name.")
        if counter > 2:
            conflicts.append({"wanted": f"{base}.pdf", "saved_as": name})
        taken.add(name.lower())
        plan[r["id"]] = name
    return plan, conflicts


def page_print(page):
    """A fingerprint of what the page looks like plus its text."""
    pix = page.get_pixmap(dpi=60, colorspace="gray", alpha=False)
    return hashlib.sha256(pix.samples + page.get_text().encode("utf-8", "replace")).hexdigest()


def content_print(doc, pages):
    return hashlib.sha256("".join(page_print(doc[p]) for p in pages).encode()).hexdigest()


def file_print(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def verify_file(path, expected_pages, expected_content):
    """Reopen a saved PDF. Returns what is wrong with it, or None."""
    try:
        with pymupdf.open(path) as doc:
            if len(doc) != expected_pages:
                return f"it has {len(doc)} pages instead of {expected_pages}"
            if content_print(doc, range(len(doc))) != expected_content:
                return "its content doesn't match the source page"
    except Exception:
        return "it can't be opened"
    return None


def taken_back(path, staging):
    """Undo one finished file after a later one failed, so a save is all or nothing."""
    try:
        patiently(os.rename, path, staging)
        return True
    except OSError:
        return False


def save_all(reminders, sources, folder, session, cancelled=lambda: False, progress=lambda done, total: None):
    """Write, reopen and check every file in a hidden folder, and only then move them into place.
    Stopping before that leaves the destination exactly as it was. Nothing is ever overwritten."""
    folder = Path(folder)
    problems = check_destination(folder, sum(r["bytes"] for r in reminders))
    if problems:
        raise SaveError(problems[0])
    plan, conflicts = plan_names(reminders, folder)
    created = not folder.exists()
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise SaveError("The destination folder could not be created. Choose another folder.") from e
    staging = folder / f"{STAGING_PREFIX}{uuid.uuid4().hex[:8]}"
    session.note_staging(staging)
    saved = []
    try:
        staging.mkdir()
        ready = []
        for n, r in enumerate(reminders):
            if cancelled():
                raise Cancelled
            source = sources[r["doc"]]
            temporary = staging / f"{n}.pdf"
            with PDF_LOCK:
                with pymupdf.open() as single:
                    for page in r["pages"]:
                        single.insert_pdf(source, from_page=page, to_page=page)
                    single.save(temporary, garbage=3)
                wrong = verify_file(temporary, len(r["pages"]), content_print(source, r["pages"]))
            if wrong:
                raise SaveError(f"The file for {r['where']} failed its check: {wrong}. Nothing was saved.")
            ready.append((r, temporary, file_print(temporary)))
            progress(n + 1, len(reminders))

        for r, temporary, fingerprint in ready:
            final = folder / plan[r["id"]]
            counter = 2
            while True:
                try:
                    patiently(os.rename, temporary, final)  # refuses to replace an existing file on Windows
                    break
                except FileExistsError:  # someone added this file a moment ago
                    final = folder / f"{r['final_name']}_{counter}.pdf"
                    counter += 1
            saved.append({"id": r["id"], "name": final.name, "print": fingerprint})
    except OSError as e:
        saved = [entry for n, entry in enumerate(saved) if not taken_back(folder / entry["name"], staging / f"{n}.back")]
        done = f"These files are already in the folder: {', '.join(entry['name'] for entry in saved)}." if saved else "Nothing was saved."
        raise SaveError(f"Windows stopped the save ({e.strerror or type(e).__name__}). {done}") from e
    finally:
        remove_staging(staging)
        session.note_staging(None)
        if created and not saved:
            try:
                folder.rmdir()  # only succeeds if empty
            except OSError:
                pass

    # Reconcile: is every expected file in the destination, unchanged from the one that was checked?
    missing = []
    for entry in saved:
        path = folder / entry["name"]
        try:
            entry["verified"] = patiently(file_print, path) == entry["print"]
        except OSError:
            entry["verified"] = False
        if not entry["verified"]:
            missing.append(entry["name"])
    return {"folder": str(folder), "expected": len(reminders), "saved": saved, "missing": missing, "conflicts": conflicts}
