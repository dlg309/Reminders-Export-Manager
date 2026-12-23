# Reminder Splitter: developer notes

An offline Windows app. Python does the work, and a Qt window shows an HTML page that talks to it through QWebChannel. There is no web server and no open port.

## Where things are

| File | What it does |
|---|---|
| `split_pledges.py` | Extraction rules: finds the fields, reads each page two ways, compares. Also runs by itself: `python split_pledges.py "Reminders.pdf" "output folder"`. |
| `reminder_app.py` | Starts the app. |
| `splitter/batch.py` | One batch from start to finish: documents, background readers, cancel, totals, saving. No window code. |
| `splitter/validate.py` | Groups pages into reminders, runs the checks, sets the status. |
| `splitter/saving.py` | Checks the destination, writes to a hidden folder, reopens and compares, then moves files into place. |
| `splitter/convert.py` | Word to PDF with the bundled LibreOffice. |
| `splitter/health.py` | The built-in self-test. |
| `splitter/workspace.py` | Settings, log, private work folder, recovery after a crash. |
| `splitter/worker.py` | Runs in the page-reading processes. |
| `splitter/desktop.py` | The window and the bridge to the page. |
| `splitter/ui/` | The page: `index.html`, `app.css`, `app.js`. |
| `packaging/` | Build scripts. `tests/` has the test suite. |

## Build

    powershell -ExecutionPolicy Bypass -File packaging\build.ps1

This creates the environment if needed, runs the tests, packages the app and writes `installer\Reminder Splitter Setup <version>.exe`. Options: `-SkipTests`, `-AppOnly`, `-InstallerOnly`. Large files stay in `%LOCALAPPDATA%\ReminderSplitterBuild`, outside OneDrive. Inno Setup must be in its `inno` folder (`winget download JRSoftware.InnoSetup`, then install with `/CURRENTUSER /DIR=...\ReminderSplitterBuild\inno`).

To release a new version, change `VERSION` in `splitter/__init__.py` and build again. Installing over an older version updates it.

## Run and test

    set PY=%LOCALAPPDATA%\ReminderSplitterBuild\venv\Scripts\python.exe
    %PY% reminder_app.py
    %PY% -m pytest -n 2 --dist loadgroup tests

- All test data is made up. Never add real letters to the tests.
- `packaging/check_word_fidelity.py` compares the converter with Microsoft Word. It needs Word.
- Set `QTWEBENGINE_REMOTE_DEBUGGING=9222` to inspect the page from Edge at `localhost:9222`. Without it no port is opened.

## Rules worth keeping

- **Nothing uncertain may be called Verified.** `test_nothing_verified_is_wrong` guards this, including on terrible scans.
- **A page is joined to the reminder before it only on positive evidence** (a "page 2 of 2" marker, or a slip naming the same donor). A page that merely can't be read stands alone as Failed, so it can't end up in someone else's file.
- **Malformed means missing.** `$15.000.00` or `111/5/2023` must never be trimmed into a smaller amount or another date. `test_random_misreads_are_never_verified_as_something_else` damages thousands of reads to guard this; extend it when you add a field.
- **A save is all or nothing.** If one file can't be moved into place, the ones before it are taken back.
- **Every page is accounted for.** `Batch.totals()` compares the pages used with the pages in the documents, and saving stops if they differ.
- **No donor details in the log.** Use `describe_error(e)`, which leaves out the message.
- **Never hold `PDF_LOCK` while waiting for `Batch.lock`** in another thread's way: take `PDF_LOCK` first.

## Assumptions to revisit

`validate.py` expects 8-digit DIs, 5-digit FNs and at least 90% reading confidence. These come from the 72 real reminders seen while building it. Anything else is flagged for review, not rejected.

## Licenses

PyMuPDF is AGPL 3.0. Anyone who receives the app may also have its source, so the build puts `source.zip` in the app folder. See `packaging/THIRD-PARTY.txt`.
