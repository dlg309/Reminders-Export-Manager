# Builds the installer from nothing but this folder and an internet connection:
#   powershell -ExecutionPolicy Bypass -File packaging\build.ps1
# Everything large goes in %LOCALAPPDATA%\ReminderSplitterBuild, outside OneDrive. The finished installer goes in "installer".
param([switch]$SkipTests, [switch]$AppOnly, [switch]$InstallerOnly)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot; $build = "$env:LOCALAPPDATA\ReminderSplitterBuild"; $python = "$build\venv\Scripts\python.exe"
function Step($text) { Write-Output "$(Get-Date -Format HH:mm:ss)  $text" }
function Check($what) { if ($LASTEXITCODE) { throw "$what failed ($LASTEXITCODE)" } }

if (-not (Test-Path $python)) {
    Step 'Creating the build environment'
    New-Item -ItemType Directory -Force $build | Out-Null
    py -3 -m venv "$build\tools"; Check 'venv'
    & "$build\tools\Scripts\python.exe" -m pip install --quiet uv; Check 'uv'
    $env:UV_PYTHON_INSTALL_DIR = "$build\python"; $env:UV_CACHE_DIR = "$build\uv-cache"
    & "$build\tools\Scripts\uv.exe" venv --managed-python --python 3.11 "$build\venv"; Check 'Python 3.11'
    & "$build\tools\Scripts\uv.exe" pip install --python $python -r "$PSScriptRoot\requirements.txt"; Check 'packages'
    # the OCR models are fetched once here and then shipped, so the app itself never downloads anything
    & $python -c "from rapidocr import RapidOCR; RapidOCR()"; Check 'OCR models'
}
$version = & $python -c "import sys; sys.path.insert(0, r'$root'); import splitter; print(splitter.VERSION)"
$app = "$build\dist\Reminder Splitter"
if (-not (Test-Path "$root\splitter\assets\sample.docx")) { & $python "$PSScriptRoot\make_assets.py"; Check 'Icon and sample letter' }

if (-not $InstallerOnly) {
    if (-not (Test-Path "$build\libreoffice\program\soffice.exe")) { Step 'Preparing LibreOffice'; & "$PSScriptRoot\prepare_libreoffice.ps1" -Build $build }
    if (-not $SkipTests) { Step 'Running the tests'; & $python -m pytest -q -p no:cacheprovider -n 2 --dist loadgroup "$root\tests"; Check 'Tests' }
    Step "Packaging version $version"
    & $python -m PyInstaller --noconfirm --log-level ERROR --distpath "$build\dist" --workpath "$build\work" "$PSScriptRoot\reminder_splitter.spec"; Check 'PyInstaller'
    Step 'Adding the Word converter, licenses and source'
    robocopy "$build\libreoffice" "$app\_internal\libreoffice" /MIR /MT:16 /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { throw 'Copying LibreOffice failed' }
    Copy-Item "$PSScriptRoot\THIRD-PARTY.txt", "$root\USER GUIDE.txt" $app
    & $python "$PSScriptRoot\source_archive.py" "$app\source.zip"; Check 'Source archive'
    Step "App folder: $([math]::Round((Get-ChildItem $app -Recurse -File | Measure-Object Length -Sum).Sum / 1MB)) MB"
}
if (-not $AppOnly) {
    Step 'Making the installer'
    New-Item -ItemType Directory -Force "$root\installer" | Out-Null
    Set-Content "$root\installer\.gitignore" '*' -Encoding ascii  # far too big for git
    & "$build\inno\ISCC.exe" /Qp "/DVersion=$version" "/DSource=$app" "/DOutput=$build\installer" "$PSScriptRoot\installer.iss"; Check 'Inno Setup'
    Move-Item "$build\installer\Reminder Splitter Setup $version.exe" "$root\installer" -Force  # only a finished file reaches OneDrive
    $setup = Get-Item "$root\installer\Reminder Splitter Setup $version.exe"
    Step "Done: $($setup.FullName) ($([math]::Round($setup.Length / 1MB)) MB, SHA-256 $((Get-FileHash $setup).Hash))"
}
$global:LASTEXITCODE = 0
