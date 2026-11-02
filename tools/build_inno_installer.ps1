$ErrorActionPreference = 'Stop'

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$InstallerScript = Join-Path $ProjectRoot 'installer\PetrolStationApp.iss'
$AppExecutable = Join-Path $ProjectRoot 'deliverable\PetrolStationApp\PetrolStationApp.exe'
$Version = Get-Content (Join-Path $ProjectRoot 'src\petrol_station_app\version.json') -Raw -Encoding UTF8 | ConvertFrom-Json

if (-not (Test-Path $AppExecutable)) {
    throw "Missing packaged application: $AppExecutable. Run build_exe.py first."
}
$BundledVersionFile = Join-Path $ProjectRoot 'deliverable\PetrolStationApp\_internal\petrol_station_app\version.json'
if (-not (Test-Path $BundledVersionFile)) {
    throw 'Packaged application version.json is missing. Rebuild the application first.'
}
$BundledVersion = Get-Content $BundledVersionFile -Raw -Encoding UTF8 | ConvertFrom-Json
$Recipe = Get-Content $InstallerScript -Raw -Encoding UTF8
if ($BundledVersion.version -ne $Version.version -or
    $BundledVersion.windows_file_version -ne $Version.windows_file_version -or
    $Recipe -notmatch ('(?m)^#define MyAppVersion "' + [regex]::Escape($Version.version) + '"\r?$') -or
    $Recipe -notmatch ('(?m)^VersionInfoVersion=' + [regex]::Escape($Version.windows_file_version) + '\r?$')) {
    throw 'Program, installer and version.json disagree. Sync the version and rebuild.'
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

$Installer = Join-Path $ProjectRoot ('deliverable\PetrolStationApp-Setup-' + $Version.version + '.exe')
if (-not (Test-Path $Installer)) {
    throw "Installer output was not created: $Installer"
}

$Hash = (Get-FileHash -Algorithm SHA256 $Installer).Hash.ToLowerInvariant()
Write-Host "Installer: $Installer"
Write-Host "SHA-256: $Hash"
