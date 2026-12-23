# PyInstaller recipe. Run through build.ps1. A folder build: it starts faster and is more dependable than one big file.
import glob, os, sys
import PySide6
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = os.path.dirname(SPECPATH)
sys.path.insert(0, ROOT)
from splitter import APP_NAME, VERSION

numbers = tuple(int(n) for n in VERSION.split(".")) + (0,)
version_file = os.path.join(workpath, "version.txt")
os.makedirs(workpath, exist_ok=True)
with open(version_file, "w", encoding="utf-8") as f:
    f.write(f"""VSVersionInfo(ffi=FixedFileInfo(filevers={numbers}, prodvers={numbers}, mask=0x3f, flags=0, OS=0x40004, fileType=1, subtype=0, date=(0, 0)),
kids=[StringFileInfo([StringTable('040904B0', [StringStruct('FileDescription', '{APP_NAME}'), StringStruct('FileVersion', '{VERSION}'),
StringStruct('ProductName', '{APP_NAME}'), StringStruct('ProductVersion', '{VERSION}'), StringStruct('OriginalFilename', '{APP_NAME}.exe')])]),
VarFileInfo([VarStruct('Translation', [1033, 1200])])])""")

# The OCR engine needs Microsoft's C++ runtime. Many PCs have it in Windows, but a clean one doesn't, so all of it goes next to Python.
runtime = [(f, ".") for pattern in ("msvcp140*.dll", "vcruntime140*.dll", "concrt140*.dll") for f in glob.glob(os.path.join(os.path.dirname(PySide6.__file__), pattern))]
assert any("msvcp140_1" in f for f, _ in runtime), "C++ runtime not found"

a = Analysis(
    [os.path.join(ROOT, "reminder_app.py")],
    pathex=[ROOT],
    binaries=runtime,
    datas=[(os.path.join(ROOT, "splitter", "ui"), "splitter/ui"), (os.path.join(ROOT, "splitter", "assets"), "splitter/assets")] + collect_data_files("rapidocr"),
    hiddenimports=collect_submodules("rapidocr", filter=lambda name: not any(x in name for x in ("paddle", "torch", "openvino", "tensorrt", "mnn"))),
    excludes=["tkinter", "matplotlib", "IPython", "pytest", "docx", "torch", "paddle", "openvino", "pandas", "scipy"],
)
exe = EXE(PYZ(a.pure), a.scripts, [], exclude_binaries=True, name=APP_NAME, icon=os.path.join(ROOT, "splitter", "assets", "icon.ico"),
          version=version_file, console=False, upx=False)
COLLECT(exe, a.binaries, a.datas, name=APP_NAME, upx=False)
