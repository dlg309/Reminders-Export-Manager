"""The app's own source, shipped with it because PyMuPDF's AGPL license asks for that when the app is shared."""
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KEEP = ("reminder_app.py", "split_pledges.py", "DEVELOPER.md", "USER GUIDE.txt", "splitter/**/*", "tests/*.py", "packaging/*")
with zipfile.ZipFile(sys.argv[1], "w", zipfile.ZIP_DEFLATED) as z:
    for pattern in KEEP:
        for path in sorted(ROOT.glob(pattern)):
            if path.is_file() and "__pycache__" not in path.parts:
                z.write(path, path.relative_to(ROOT))
