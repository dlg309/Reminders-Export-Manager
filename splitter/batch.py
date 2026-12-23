"""One batch of documents from start to finish. Knows nothing about the window, so tests can drive it directly."""
import re
import shutil
import threading
import time
from collections import Counter, deque
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path

import pymupdf

import split_pledges as engine

from . import convert, saving, validate, worker
from .workspace import PDF_LOCK, describe_error, log

PAGE_TIMEOUT = 300  # seconds before a stuck page is given up on
SHOWN = ("id", "doc", "pages", "where", "name", "slip_name", "di", "fn", "pledge_date", "letter_date", "pledged", "due", "how", "status",
         "found_status", "problems", "notes", "checks", "final_name", "auto_name", "edited", "reviewed", "saved_as")


class Batch:
    def __init__(self, session, changed=lambda: None):
        self.session, self.changed = session, changed
        self.lock = threading.RLock()  # guards the state below; never held during slow work, so the window stays responsive
        self.pool = None
        self.thread = None
        self.stop = threading.Event()
        self._next = 0
        self._reset()

    def _reset(self):
        self.docs, self.results = [], {}
        self.names, self.reviewed, self.saved = {}, set(), {}
        self.joined, self.separate = set(), set()
        self.phase, self.elapsed, self.started, self.report = "idle", 0.0, 0.0, None
        self.save_progress = None
        self._cache = None

    def _touch(self):
        self._cache = None
        self.changed()

    # ---------- documents ----------

    def add(self, paths):
        """Take private copies of the documents. Returns messages about any that can't be used."""
        messages = []
        for path in map(Path, paths):
            problem = self._add_one(path)
            if problem:
                messages.append({"file": path.name, "message": problem})
        self._touch()
        return messages

    def _add_one(self, path):
        kind = path.suffix.lower()
        if kind == ".doc":
            return "Old .doc files aren't supported. Open it in Word, save it as .docx, and add that."
        if kind not in (".pdf", ".docx"):
            return "Only PDF and Word (.docx) documents can be added."
        try:
            if not path.is_file():
                return "The file could not be found."
            if self.phase == "saving":
                return "Wait until saving has finished, then add it."
            with self.lock:
                number, self._next = self._next, self._next + 1
            copy = self.session.folder / f"document-{number}{kind}"
            shutil.copyfile(path, copy)
            fingerprint = saving.file_print(copy)
        except PermissionError:
            return "Windows won't let the app read this file. Close it in other programs and check its permissions."
        except OSError:
            return "The file could not be copied for processing. Check that there is free disk space."
        doc = {"id": number, "name": path.name, "kind": kind[1:], "original": str(path), "copy": str(copy), "print": fingerprint,
               "pdf": None, "pages": None, "page_bytes": 0, "state": "waiting", "problem": None, "notes": []}
        if kind == ".pdf":
            found = self._open_pdf(copy)
        else:
            problem = convert.check_docx(copy)
            found = {"state": "failed", "problem": problem} if problem else {}
        with self.lock:
            if any(d["print"] == fingerprint for d in self.docs):
                copy.unlink(missing_ok=True)
                return "This document is already in the batch."
            self.docs.append(doc)
            self._found(doc, found)
            self.report = None
        return None

    def _found(self, doc, found):
        doc.update(found)
        for page in range(doc["pages"] or 0):
            self.results[(doc["id"], page)] = None

    @staticmethod
    def _open_pdf(path):
        """Count pages, or say why the PDF can't be used. A bad document stays listed so it is never lost."""
        try:
            with PDF_LOCK, pymupdf.open(path) as pdf:
                if pdf.needs_pass:
                    raise ValueError("It is password-protected. Remove the password and add it again.")
                if not pdf.is_pdf or not len(pdf):
                    raise ValueError("It has no pages, or is not really a PDF.")
                return {"pdf": str(path), "pages": len(pdf), "page_bytes": Path(path).stat().st_size / len(pdf)}
        except ValueError as e:
            return {"state": "failed", "problem": str(e)}
        except Exception:
            return {"state": "failed", "problem": "It is damaged and can't be opened. Get a fresh copy and add that."}

    def remove(self, doc_id):
        with self.lock:
            if self.phase != "idle":
                raise saving.SaveError("Stop processing before removing a document.")
            for d in [d for d in self.docs if d["id"] == doc_id]:
                self.docs.remove(d)
                self._forget(d)
        self._touch()

    def _forget(self, d):
        for key in [k for k in self.results if k[0] == d["id"]]:
            del self.results[key]
        for path in {d["copy"], d["pdf"]} - {None}:
            engine.docs.pop(path, None)
            Path(path).unlink(missing_ok=True)

    def clear(self):
        """Stop everything and delete the working copies. The original documents are never touched."""
        self.cancel(wait_for_it=True)
        with PDF_LOCK, self.lock:  # PDF_LOCK first: a preview may still be drawing one of these pages
            for d in self.docs:
                self._forget(d)
            self._reset()
        self._touch()

    # ---------- reading ----------

    def unread(self):
        with self.lock:
            waiting = sum(1 for d in self.docs if d["state"] == "waiting" and d["pages"] is None)
            return waiting + sum(1 for r in self.results.values() if r is None)

    def process(self):
        with self.lock:
            if self.phase != "idle" or not self.unread():
                return False
            self.phase, self.started, self.report = "processing", time.monotonic(), None
            self.stop.clear()
            self.thread = threading.Thread(target=self._run, daemon=True)
            self.thread.start()
        self._touch()
        return True

    def cancel(self, wait_for_it=False):
        """Stop reading or saving. Pages already read are kept, and Process Reminders carries on from there."""
        self.stop.set()
        end = time.monotonic() + 60
        while wait_for_it and self.phase != "idle" and time.monotonic() < end:
            time.sleep(0.05)

    def _run(self):
        try:
            self._read_everything()
        except Exception as e:
            log.error("processing stopped: %s", describe_error(e))
        finally:
            if self.stop.is_set():
                self._drop_pool()
            with self.lock:
                self.elapsed += time.monotonic() - self.started
                self.started, self.phase = 0.0, "idle"
                for d in self.docs:
                    if d["state"] in ("reading", "converting"):
                        d["state"] = "stopped" if d["pages"] else "waiting"
                counts = Counter(r["status"] for r in self.reminders())
            log.info("processed: documents=%d pages=%d cancelled=%s %s", len(self.docs), len(self.results), self.stop.is_set(), dict(counts))
            self._touch()

    def _read_everything(self):
        tasks, suspects, running = deque(), [], {}
        converting = threading.Thread(target=self._convert_all, args=(tasks,), daemon=True)
        with self.lock:
            for d in self.docs:
                if d["pages"] and d["state"] != "failed":
                    self._queue(d, tasks)
        converting.start()
        while not self.stop.is_set():
            alone = not tasks and not converting.is_alive() and suspects and not running
            while tasks and len(running) < engine.WORKERS + 1:
                key = tasks.popleft()
                running[self._submit(key)] = (key, time.monotonic(), False)
            if alone:  # a page that was being read when a worker crashed is retried by itself
                key = suspects.pop()
                running[self._submit(key)] = (key, time.monotonic(), True)
            if not running:
                if converting.is_alive():
                    time.sleep(0.1)
                    continue
                if tasks:
                    continue
                break
            done, _ = wait(running, timeout=0.2, return_when=FIRST_COMPLETED)
            crashed = False
            for future in done:
                key, _, isolated = running.pop(future)
                try:
                    self._store(key, future.result())
                except BrokenProcessPool:
                    crashed = True
                    if isolated:
                        self._store(key, worker.failed("Reading this page crashed twice"))
                    else:
                        suspects.append(key)
                except Exception as e:
                    self._store(key, worker.failed(f"This page could not be read ({type(e).__name__})"))
            now = time.monotonic()
            stuck = [f for f, (_, since, _) in running.items() if now - since > PAGE_TIMEOUT]
            if crashed or stuck:
                for future in stuck:
                    key = running.pop(future)[0]
                    self._store(key, worker.failed("Reading this page took too long"))
                suspects += [key for key, _, _ in running.values()]
                running.clear()
                self._drop_pool()
                log.warning("restarted the page readers (crashed=%s, stuck=%d)", crashed, len(stuck))
        converting.join(15)

    def _queue(self, d, tasks):
        keys = [(d["id"], p) for p in range(d["pages"]) if self.results[(d["id"], p)] is None]
        if keys:
            d["state"] = "reading"
            tasks.extend(keys)

    def _convert_all(self, tasks):
        for d in list(self.docs):
            if d["kind"] != "docx" or d["state"] != "waiting" or d["pages"] or self.stop.is_set():
                continue
            d["state"] = "converting"
            self._touch()
            try:
                pdf = convert.docx_to_pdf(d["copy"], self.session.folder, self.stop.is_set)
                notes = convert.fidelity_notes(d["copy"], pdf)
                found = self._open_pdf(pdf)
                with self.lock:
                    self._found(d, found)
                    d["notes"] = notes
                    if d["pages"]:
                        self._queue(d, tasks)
            except convert.Cancelled:
                d["state"] = "waiting"
            except convert.ConversionError as e:
                d.update(state="failed", problem=str(e))
            except Exception as e:
                log.error("conversion failed: %s", describe_error(e))
                d.update(state="failed", problem="This Word document could not be converted. Save it as a PDF in Word and add that instead.")
            self._touch()

    def _submit(self, key):
        if self.pool is None:
            self.pool = ProcessPoolExecutor(engine.WORKERS, initializer=worker.start)
        doc = next(d for d in self.docs if d["id"] == key[0])
        try:
            return self.pool.submit(worker.read, doc["pdf"], key[1])
        except BrokenProcessPool:
            self._drop_pool()
            return self._submit(key)

    def _store(self, key, result):
        with self.lock:
            if key in self.results:
                self.results[key] = result
                if all(r is not None for (d, _), r in self.results.items() if d == key[0]):
                    next(d for d in self.docs if d["id"] == key[0])["state"] = "done"
        self._touch()

    def _drop_pool(self):
        pool, self.pool = self.pool, None
        if pool:
            processes = list((pool._processes or {}).values())
            pool.shutdown(wait=False, cancel_futures=True)
            for p in processes:
                p.terminate()

    def close(self):
        self.clear()
        self._drop_pool()

    # ---------- reminders ----------

    def reminders(self):
        """Every reminder in document order, checked. Pages not read yet are listed with status None."""
        return self._built()[0]

    def skipped(self):
        return self._built()[1]

    def _built(self):
        with self.lock:
            if self._cache is None:
                self._cache = self._build()
            return self._cache

    def _build(self):
        ready, waiting, skipped = [], [], []
        several = len(self.docs) > 1
        for d in self.docs:
            if not d["pages"]:
                continue
            results = [self.results[(d["id"], p)] for p in range(d["pages"])]
            name = f" of {d['name']}" if several else ""
            if all(results):
                groups, blank = validate.group_pages(results, {p for i, p in self.joined if i == d["id"]}, {p for i, p in self.separate if i == d["id"]})
            else:  # still reading: show finished pages one by one, group them once the document is complete
                groups, blank = [], []
                for p, result in enumerate(results):
                    if result is None:
                        rid = f"{d['id']}-{p}"
                        waiting.append({**dict.fromkeys(SHOWN), "id": rid, "doc": d["id"], "pages": [p], "where": f"page {p + 1}{name}", "problems": [], "notes": [], "checks": []})
                        continue
                    found, empty = validate.group_pages([result])
                    for g in found:
                        g["pages"] = [p]
                    groups += found
                    blank += [{**e, "page": p} for e in empty]
            skipped += [{**e, "doc": d["id"], "document": d["name"], "where": f"page {e['page'] + 1}{name}"} for e in blank]
            for g in groups:
                pages = g["pages"]
                rid = f"{d['id']}-{pages[0]}"
                label = f"page {pages[0] + 1}" if len(pages) == 1 else f"pages {', '.join(str(p + 1) for p in pages)}"
                automatic = validate.automatic_name(g)
                contents = [results[p].get("content") for p in pages]
                ready.append({**g, "id": rid, "doc": d["id"], "where": label + name, "auto_name": automatic, "final_name": self.names.get(rid, automatic),
                              "edited": rid in self.names, "reviewed": rid in self.reviewed, "content": "".join(contents) if all(contents) else None,
                              "bytes": d["page_bytes"] * len(pages), "saved_as": self.saved.get(rid)})
        validate.evaluate(ready)
        order = {d["id"]: n for n, d in enumerate(self.docs)}
        return sorted(ready + waiting, key=lambda r: (order[r["doc"]], r["pages"][0])), skipped

    def _find(self, rid):
        r = next((r for r in self.reminders() if r["id"] == rid and r["status"]), None)
        if not r:
            raise saving.SaveError("That reminder is no longer in the list.")
        return r

    def rename(self, rid, name):
        """Set a filename (without .pdf). Typing the automatic name again undoes the edit."""
        with self.lock:
            r = self._find(rid)
            if self.phase == "saving":
                raise saving.SaveError("Wait until saving has finished.")
            name = name.strip()
            if name.lower().endswith(".pdf"):
                name = name[:-4].strip()
            problem = validate.name_problem(name)
            if problem:
                raise saving.SaveError(problem)
            if name == r["auto_name"]:
                self.names.pop(rid, None)
            else:
                self.names[rid] = name
            if name != r["final_name"]:
                self.saved.pop(rid, None)
        self._touch()

    def review(self, rid, reviewed=True):
        """The user compared this reminder with its page."""
        with self.lock:
            self._find(rid)
            (self.reviewed.add if reviewed else self.reviewed.discard)(rid)
        self._touch()

    def regroup(self, rid, action, page=None):
        """'join' adds this reminder to the one before it; 'separate' takes a page back out."""
        with self.lock:
            r = self._find(rid)
            if self.phase != "idle":
                raise saving.SaveError("Wait until every page has been read.")
            if action == "join":
                key = (r["doc"], r["pages"][0])
                if not any(o["doc"] == r["doc"] and o["pages"][0] < r["pages"][0] for o in self.reminders()):
                    raise saving.SaveError("There is no earlier reminder in this document to join.")
                self.joined.add(key)
                self.separate.discard(key)
            else:
                key = (r["doc"], page)
                if page not in r["pages"][1:]:
                    raise saving.SaveError("That page can't be separated.")
                self.separate.add(key)
                self.joined.discard(key)
            # Earlier edits and approvals were about different pages, so they no longer apply
            before = [o["id"] for o in self.reminders() if o["doc"] == r["doc"] and o["pages"][0] < r["pages"][0]]
            for changed in (r["id"], f"{key[0]}-{key[1]}", *before[-1:]):
                self.names.pop(changed, None)
                self.reviewed.discard(changed)
                self.saved.pop(changed, None)
        self._touch()

    def page_image(self, doc_id, page, width):
        with self.lock:
            d = next((d for d in self.docs if d["id"] == doc_id and d["pdf"]), None)
        if not d or not 0 <= page < d["pages"]:
            raise saving.SaveError("That page is not available.")
        with PDF_LOCK:
            p = engine.open_pdf(d["pdf"])[page]
            zoom = max(80, min(2400, width)) / p.rect.width
            return p.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False).tobytes("png")

    # ---------- totals ----------

    def month(self):
        """'November 2026', from the letters' dates or else a document's name."""
        dates = Counter(r["letter_date"] for r in self.reminders() if r["letter_date"])
        if dates:
            month, _, year = dates.most_common(1)[0][0].split()
            return f"{month} {year}"
        for d in self.docs:
            m = re.search(rf"({engine.MONTHS})\s+(\d{{4}})", d["name"], re.I)
            if m:
                return f"{m[1].title()} {m[2]}"
        return ""

    def totals(self):
        """Every source page must be in a reminder, skipped with a reason, or still unread. Anything else is missing."""
        with self.lock:
            rows = self.reminders()
            read = [r for r in rows if r["status"]]
            count = Counter(r["status"] for r in read)
            expected = set(self.results)
            used = Counter((r["doc"], p) for r in rows for p in r["pages"])
            used.update((s["doc"], s["page"]) for s in self.skipped())
            pledged, due = ([engine.amount(r[f]) for r in read] for f in ("pledged", "due"))
            return {
                "documents": len(self.docs), "documents_failed": sum(d["state"] == "failed" for d in self.docs),
                "pages": len(expected), "unread": self.unread(), "skipped": len(self.skipped()),
                "missing": len(expected - set(used)), "repeated": sum(n > 1 for n in used.values()),
                "reminders": len(read), "extracted": sum(all(r[f] for f in engine.FILE_FIELDS) for r in read),
                "verified": count[validate.VERIFIED], "review": count[validate.REVIEW], "failed": count[validate.FAILED], "manual": count[validate.MANUAL],
                "matched": sum(r["found_status"] == validate.VERIFIED for r in read),
                "pledged": round(sum(a or 0 for a in pledged), 2), "pledged_missing": sum(a is None for a in pledged),
                "due": round(sum(a or 0 for a in due), 2), "due_missing": sum(a is None for a in due),
                "how": dict(Counter("Text + OCR" if (r["how"] or "").startswith("Text") else "OCR twice" for r in read)),
                "saved": sum(r["id"] in self.saved for r in read),
            }

    def snapshot(self):
        with self.lock:
            running = time.monotonic() - self.started if self.started else 0
            return {
                "phase": self.phase, "elapsed": round(self.elapsed + running, 1), "month": self.month(),
                "documents": [{k: d[k] for k in ("id", "name", "kind", "pages", "state", "problem", "notes")} for d in self.docs],
                "reminders": [{k: r.get(k) for k in SHOWN} for r in self.reminders()],
                "skipped": self.skipped(), "totals": self.totals(), "save_progress": self.save_progress, "report": self.report,
            }

    # ---------- saving ----------

    def choose(self, which):
        """The reminders a save would write: 'ready' leaves out anything still flagged, 'all' takes everything."""
        rows = [r for r in self.reminders() if r["status"]]
        if which == "ready":
            rows = [r for r in rows if r["status"] in (validate.VERIFIED, validate.MANUAL)]
        new = [r for r in rows if r["id"] not in self.saved]
        return new or rows

    def save(self, folder, which="all"):
        """Save and verify. Returns the completion report; raises SaveError or Cancelled with nothing half-written."""
        with self.lock:
            if self.phase != "idle":
                raise saving.SaveError("Wait until processing has finished.")
            if self.unread():
                raise saving.SaveError("Some pages have not been read yet. Press Process Reminders to finish them, or remove that document.")
            totals = self.totals()
            if totals["missing"] or totals["repeated"]:
                raise saving.SaveError("The pages don't add up, so nothing was saved. Clear the batch and process it again.")
            chosen = self.choose(which)
            if not chosen:
                raise saving.SaveError("There is nothing to save.")
            self.phase = "saving"
            self.stop.clear()
        started = time.monotonic()
        sources = {}

        def progress(done, total):
            self.save_progress = {"done": done, "total": total}
            self.changed()

        try:
            with PDF_LOCK:
                sources.update({d["id"]: pymupdf.open(d["pdf"]) for d in self.docs if d["pdf"]})
            result = saving.save_all(chosen, sources, folder, self.session, self.stop.is_set, progress)
            with self.lock:
                self.saved.update({e["id"]: e["name"] for e in result["saved"] if e["verified"]})
                self._cache = None
            self.report = self._report(result, chosen, time.monotonic() - started)
            log.info("saved: expected=%d verified=%d", result["expected"], sum(e["verified"] for e in result["saved"]))
            return self.report
        except (saving.SaveError, convert.Cancelled) as e:
            log.info("save stopped: %s", type(e).__name__)
            raise
        finally:
            with PDF_LOCK:
                for source in sources.values():
                    source.close()
            self.save_progress = None
            self.phase = "idle"
            self._touch()

    def originals_unchanged(self):
        """Compare each source document with the copy taken when it was added. None if it has been moved."""
        states = []
        for d in self.docs:
            try:
                states.append(saving.file_print(d["original"]) == d["print"])
            except OSError:
                states.append(None)
        return states

    def _report(self, result, chosen, seconds):
        totals = self.totals()
        good = sum(e["verified"] for e in result["saved"])
        states = self.originals_unchanged()
        kept = {r["id"] for r in chosen} | set(self.saved)
        left_out = [{"where": r["where"], "status": r["status"], "name": r["final_name"]} for r in self.reminders() if r["id"] not in kept]
        return {
            **totals, "folder": result["folder"], "expected": result["expected"], "saved_now": good, "files": [e["name"] for e in result["saved"]],
            "unverified_files": result["missing"], "conflicts": result["conflicts"], "left_out": left_out,
            "failed_documents": [{"name": d["name"], "problem": d["problem"]} for d in self.docs if d["state"] == "failed"],
            "skipped_pages": self.skipped(), "seconds": round(self.elapsed, 1), "save_seconds": round(seconds, 1),
            "originals_changed": sum(s is False for s in states), "originals_moved": sum(s is None for s in states),
            "complete": good == result["expected"] and not result["missing"],
        }
