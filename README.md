# Reminders Export Manager

Reminders Export Manager turns a batch of pledge letters into individually named PDFs. It reads text and scanned pages, flags conflicting values for review, and checks the exported files against their source pages. The Windows app processes documents on the computer running it.

The current window title is **Reminder Splitter**. The source entry point is `reminder_app.py`.

## Export a batch

1. Select **Add files** or drop PDF and DOCX files into the window. Choose the output folder under **Save to**.
2. Select **Process Reminders**. The app reads the documents and groups related pages.
3. Open **Needs review**. Compare the donor, identifiers, pledge date and amounts with the page preview. Check page grouping and correct filenames before saving.
4. Save the reviewed reminders. Compare the completion report with the original page count and investigate failed, skipped or missing pages before distributing files.

For example, a fictional donor named Rowan Example with donor ID 12345678, a May 12, 2024 pledge and fund number 50001 would produce `Example 12345678 5-12-2024 50001.pdf`. The fund number distinguishes two pledges from the same donor on the same day.

| Status | What to do |
| --- | --- |
| Verified | The automatic checks agreed. Spot-check the source before distribution. |
| Needs Review | Inspect the reported discrepancy against the original. |
| Manually Reviewed | Confirm that the accepted values and filename match the source. |
| Failed | Investigate the source file or processing error before retrying. |

## Run from source

Use 64-bit Windows, Python 3.11 and a checkout containing the application source. The documentation and workflow alone cannot launch the app. Run these commands in PowerShell from the project root.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r packaging\requirements.txt
.\.venv\Scripts\python.exe -c "from rapidocr import RapidOCR; RapidOCR()"
.\.venv\Scripts\python.exe packaging\make_assets.py
```

Initial setup downloads dependencies and OCR models. The asset generator writes the icon and a fictional Word letter used by diagnostics. For DOCX input, point the app to an installed copy of LibreOffice before starting it. Adjust the path if necessary.

```powershell
$env:REMINDER_SPLITTER_SOFFICE = 'C:\Program Files\LibreOffice\program\soffice.exe'
.\.venv\Scripts\python.exe reminder_app.py
```

PDF processing works without LibreOffice. The full diagnostic suite requires it. After setup, document processing runs offline. If a check fails, open **System health** and select **Run Diagnostics**. For unexpected DOCX page breaks, compare the converted preview against the original, including the fonts and margins.

## Test changes

Use generated letters and temporary directories. Run the focused checks first, then run the full Windows suite with LibreOffice configured.

```powershell
.\scripts\test.ps1 -Python .\.venv\Scripts\python.exe -Quick
.\scripts\test.ps1 -Python .\.venv\Scripts\python.exe
```

The local test script runs without GitHub access. If you already use the build environment, pass `-Python "$env:LOCALAPPDATA\ReminderSplitterBuild\venv\Scripts\python.exe"` instead. The suite exercises extraction, OCR, date and amount validation, duplicate handling, page grouping, Word conversion, recovery and export verification. The Windows workflow in [tests.yml](.github/workflows/tests.yml) runs on pushes, pull requests and manual dispatch once published to GitHub. It needs the application source and tests in the same checkout. It fails if those files are missing.

## Protect donor records

- Keep real input and output folders outside the repository. Never include real reminders in tests, screenshots, issues, logs or commits.
- Review `git status --short` and `git diff --cached` before committing. Stage only intended paths. Ignore rules do not remove tracked files or redact source code.
- Report issues with fictional examples. Do not attach the original letter.

## Development

See `DEVELOPER.md` for the module map and packaging instructions. The app, test workflow and installer use the dependency versions in `packaging/requirements.txt`.

Use `develop` for integration and `main` for reviewed releases. Start work on the relevant feature branch. Run the tests before bringing changes back into `develop`.

| Branch | Scope |
| --- | --- |
| `feature/desktop-app` | Windows application and background processing |
| `feature/ui-redesign` | Review table, page previews and accessibility |
| `feature/docx-support` | Word conversion and layout checks |
| `feature/automated-testing` | Diagnostics, regression tests and continuous integration |
| `feature/windows-installer` | Windows packaging and installer verification |
