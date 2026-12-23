# Builds the trimmed LibreOffice that ships inside the app, from the official MSI. Nothing is installed.
param([string]$Build = "$env:LOCALAPPDATA\ReminderSplitterBuild")
$ErrorActionPreference = 'Stop'
$full = "$Build\lo-full"; $slim = "$Build\libreoffice"

if (-not (Test-Path "$full\program\soffice.exe")) {
    $msi = Get-ChildItem "$Build\downloads\lo" -Filter *.msi -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $msi) {
        New-Item -ItemType Directory -Force "$Build\downloads\lo" | Out-Null
        winget download --id TheDocumentFoundation.LibreOffice --exact --architecture x64 --download-directory "$Build\downloads\lo" --accept-source-agreements --accept-package-agreements
        $msi = Get-ChildItem "$Build\downloads\lo" -Filter *.msi | Select-Object -First 1
    }
    $signature = Get-AuthenticodeSignature $msi.FullName
    if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notlike '*The Document Foundation*') { throw 'The LibreOffice download is not signed by The Document Foundation.' }
    $p = Start-Process msiexec.exe -ArgumentList '/a', "`"$($msi.FullName)`"", '/qn', "TARGETDIR=`"$full`"" -Wait -PassThru
    if ($p.ExitCode) { throw "Unpacking LibreOffice failed ($($p.ExitCode))" }
}

# Help, artwork, templates and every dictionary except English are not needed to convert a document
$skip = 'help', 'readmes', 'presets', 'System', 'System64', 'Fonts', 'share\gallery', 'share\template', 'share\wizards', 'share\autotext', 'share\firebird', 'share\xpdfimport'
$skip = $skip | ForEach-Object { "$full\$_" }
$skip += Get-ChildItem "$full\share\extensions" -Directory | Where-Object Name -ne 'dict-en' | ForEach-Object FullName
robocopy $full $slim /MIR /MT:16 /NFL /NDL /NJH /NJS /NP /XD $skip /XF *.msi | Out-Null
if ($LASTEXITCODE -ge 8) { throw "Copy failed ($LASTEXITCODE)" }
# keep one icon theme; a hidden converter never draws the others
Get-ChildItem "$slim\share\config" -Filter 'images_*.zip' | Where-Object Name -ne 'images_colibre.zip' | Remove-Item -Force

# A clean PC may lack the C++ runtime, and may lack Calibri and Cambria: ship LibreOffice's own copies beside it
Get-ChildItem "$full\System64" -Recurse -File -Filter *.dll | Copy-Item -Destination "$slim\program" -Force
New-Item -ItemType Directory -Force "$slim\share\fonts\truetype" | Out-Null
Get-ChildItem "$full\Fonts" -Recurse -File -Include *.ttf, *.otf | Copy-Item -Destination "$slim\share\fonts\truetype" -Force

$mb = [math]::Round((Get-ChildItem $slim -Recurse -File | Measure-Object Length -Sum).Sum / 1MB)
Write-Output "LibreOffice ready: $mb MB at $slim"
$global:LASTEXITCODE = 0
