# cspell:words soffice LOCALAPPDATA docx registrymodifications rfonts taskkill basefont
"""Word documents to PDF with the bundled LibreOffice. Works offline and never opens the original:
it converts the copy it is given."""
import os
import re
import shutil
import subprocess
import time
import zipfile
from pathlib import Path

import pymupdf

from .workspace import PDF_LOCK, resource


class ConversionError(Exception):
    """A problem worth showing to the user as it is."""


class Cancelled(Exception):
    pass


# No update checks, no first-run windows, and never fetch pictures or data linked from the web
PROFILE = """<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry" xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="BlockUntrustedRefererLinks" oor:op="fuse"><value>true</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="DisableMacrosExecution" oor:op="fuse"><value>true</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="DisableActiveContent" oor:op="fuse"><value>true</value></prop></item>
<item oor:path="/org.openoffice.Office.Writer/Content/Update"><prop oor:name="Link" oor:op="fuse"><value>0</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Misc"><prop oor:name="FirstRun" oor:op="fuse"><value>false</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Misc"><prop oor:name="CrashReport" oor:op="fuse"><value>false</value></prop></item>
<item oor:path="/org.openoffice.Setup/Office"><prop oor:name="ooSetupInstCompleted" oor:op="fuse"><value>true</value></prop></item>
</oor:items>
"""


def find_soffice():
    """The bundled converter, or the build folder's copy when running from source."""
    candidates = [resource("libreoffice", "program", "soffice.exe")]
    if os.environ.get("REMINDER_SPLITTER_SOFFICE"):
        candidates.insert(0, Path(os.environ["REMINDER_SPLITTER_SOFFICE"]))
    candidates.append(Path(os.environ.get("LOCALAPPDATA", ""), "ReminderSplitterBuild", "libreoffice", "program", "soffice.exe"))
    return next((c for c in candidates if c.is_file()), None)


def check_docx(path):
    """Say in plain words why a .docx can't be used, or None if it looks fine."""
    with open(path, "rb") as f:
        start = f.read(8)
    if start.startswith(b"\xd0\xcf\x11\xe0"):
        return "It is password-protected, or an old .doc file renamed to .docx. Save an unprotected .docx copy and add that."
    try:
        with zipfile.ZipFile(path) as z:
            if "word/document.xml" not in z.namelist():
                return "It is not a Word document."
            if z.testzip() is not None:
                return "The file is damaged."
    except (zipfile.BadZipFile, OSError, RuntimeError):
        return "The file is damaged or is not a Word document."
    return None


def kill_tree(process):
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        process.wait(10)
    except subprocess.TimeoutExpired:
        pass


def docx_to_pdf(docx, work, cancelled=lambda: False, timeout=240):
    """Convert one copy of a Word document. Returns the PDF's path."""
    soffice = find_soffice()
    if not soffice:
        raise ConversionError("The Word converter is missing. Reinstall Reminder Splitter to restore it.")
    docx, work = Path(docx), Path(work)
    profile = work / "converter-profile"
    if not profile.exists():
        (profile / "user").mkdir(parents=True)
        (profile / "user" / "registrymodifications.xcu").write_text(PROFILE, "utf-8")
    out = work / "converted"
    out.mkdir(exist_ok=True)
    pdf = out / f"{docx.stem}.pdf"
    pdf.unlink(missing_ok=True)

    process = subprocess.Popen(
        [str(soffice), "--headless", "--norestore", "--nolockcheck", f"-env:UserInstallation={profile.resolve().as_uri()}",
         "--convert-to", "pdf:writer_pdf_Export", "--outdir", str(out), str(docx)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    end = time.monotonic() + timeout
    while process.poll() is None:
        if cancelled():
            kill_tree(process)
            raise Cancelled
        if time.monotonic() > end:
            kill_tree(process)
            shutil.rmtree(profile, ignore_errors=True)
            raise ConversionError("Converting this Word document took too long. Save it as a PDF in Word and add that instead.")
        time.sleep(0.1)
    if not pdf.is_file():
        raise ConversionError("This Word document could not be converted. Save it as a PDF in Word and add that instead.")
    return pdf


def fidelity_notes(docx, pdf):
    """Signs that the converted pages may not look the way Word shows them."""
    notes = []
    with zipfile.ZipFile(docx) as z:
        names = z.namelist()
        def read(name):
            return z.read(name).decode("utf-8", "replace") if name in names else ""
        properties, body = read("docProps/app.xml"), read("word/document.xml") + read("word/styles.xml")
    with PDF_LOCK, pymupdf.open(pdf) as doc:
        pages = len(doc)
        used = {re.sub(r"[^a-z]", "", font[3].split("+")[-1].lower()) for page in doc for font in page.get_fonts()}
    counted = re.search(r"<Pages>(\d+)</Pages>", properties)
    if counted and int(counted[1]) > 1 and int(counted[1]) != pages:
        notes.append(f"Word last counted {counted[1]} pages, but the converted copy has {pages}. Check that pages break in the right places.")
    wanted = set(re.findall(r'w:rFonts[^>]*?w:ascii="([^"]+)"', body))
    missing = sorted(f for f in wanted if not any(re.sub(r"[^a-z]", "", f.lower()) in u for u in used))
    missing = [f for f in missing if not font_installed(f)]
    if missing:
        notes.append(f"Font not installed on this computer: {', '.join(missing)}. A similar font was used.")
    return notes


def font_installed(name):
    import winreg

    key = re.sub(r"[^a-z0-9]", "", name.lower())
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts") as k:
                for i in range(winreg.QueryInfoKey(k)[1]):
                    if re.sub(r"[^a-z0-9]", "", winreg.EnumValue(k, i)[0].lower()).startswith(key):
                        return True
        except OSError:
            continue
    return False
