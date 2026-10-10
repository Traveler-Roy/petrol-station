$ErrorActionPreference = 'Stop'

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$InstallerScript = Join-Path $ProjectRoot 'installer\PetrolStationApp.iss'
$AppExecutable = Join-Path $ProjectRoot 'deliverable\PetrolStationApp\PetrolStationApp.exe'

if (-not (Test-Path $AppExecutable)) {
    throw "Missing packaged application: $AppExecutable. Run build_exe.py first."
}

$Candidates = @(@(
    (Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe'),
    (Join-Path $env:ProgramFiles 'Inno Setup 6\ISCC.exe'),
    (Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe')
) | Where-Object { $_ -and (Test-Path $_) })

if (-not $Candidates) {
    throw 'Inno Setup 6 was not found. Install JRSoftware.InnoSetup, then retry.'
}

& $Candidates[0] $InstallerScript
if ($LASTEXITCODE -ne 0) {
    throw "Inno Setup compilation failed with exit code $LASTEXITCODE."
}

$Installer = Join-Path $ProjectRoot 'deliverable\PetrolStationApp-Setup-3.0.0-r3-test.9.exe'
if (-not (Test-Path $Installer)) {
    throw "Installer output was not created: $Installer"
}

$Hash = (Get-FileHash -Algorithm SHA256 $Installer).Hash.ToLowerInvariant()
Write-Host "Installer: $Installer"
Write-Host "SHA-256: $Hash"
