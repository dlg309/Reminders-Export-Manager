# Run from PowerShell. This script never installs packages or contacts GitHub.
[CmdletBinding()]
param(
    [string]$Python = 'python',
    [switch]$Quick
)
$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
try {
    foreach ($path in 'split_pledges.py', 'splitter/desktop.py', 'tests/conftest.py') {
        if (!(Test-Path -LiteralPath $path -PathType Leaf)) {
            throw "Missing $path. Run this from a checkout containing the application and tests."
        }
    }
    if ($Quick) {
        $targets = @('tests/test_engine.py', 'tests/test_validate.py')
    } else {
        $targets = @('tests')
        & $Python -c "from splitter.desktop import main; import rapidocr, onnxruntime"
        if ($LASTEXITCODE) { throw 'Desktop import failed. Check packaging/requirements.txt.' }
        foreach ($asset in 'splitter/assets/icon.ico', 'splitter/assets/sample.docx') {
            if (!(Test-Path -LiteralPath $asset -PathType Leaf)) {
                throw "Missing $asset. Run packaging/make_assets.py with your project Python first."
            }
        }
    }
    & $Python -m pytest -q --tb=short --strict-markers @targets
    if ($LASTEXITCODE) { throw "pytest returned exit code $LASTEXITCODE." }
} finally {
    Pop-Location
}
