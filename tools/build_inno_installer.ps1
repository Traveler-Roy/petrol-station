param(
    [string]$PackageDir = $env:PETROL_PACKAGE_DIR,
    [string]$DeliveryDir = $env:PETROL_DELIVERY_DIR
)

$ErrorActionPreference = 'Stop'

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$InstallerScript = Join-Path $ProjectRoot 'installer\PetrolStationApp.iss'
if (-not $PackageDir) { $PackageDir = Join-Path $ProjectRoot 'deliverable\PetrolStationApp' }
if (-not $DeliveryDir) { $DeliveryDir = Join-Path $ProjectRoot 'deliverable' }
$AppExecutable = Join-Path $PackageDir 'PetrolStationApp.exe'

if (-not (Test-Path $AppExecutable)) {
    throw "Missing packaged application: $AppExecutable. Run build_exe.py first."
}
$PackageDir = (Resolve-Path -LiteralPath $PackageDir).Path
$DeliveryDir = [System.IO.Path]::GetFullPath($DeliveryDir)

$Commit = $env:PETROL_SOURCE_COMMIT
if (-not $Commit -or $Commit -cnotmatch '^[0-9a-f]{40}$') {
    throw 'Installer builds require the complete PETROL_SOURCE_COMMIT, never a short SHA or nogit.'
}
$SourceFiles = @(Get-ChildItem -LiteralPath $PackageDir -Filter '_source_commit' -Recurse -File)
$IdFiles = @(Get-ChildItem -LiteralPath $PackageDir -Filter '_build_id' -Recurse -File)
if ($SourceFiles.Count -ne 1 -or $IdFiles.Count -ne 1) {
    throw 'Expected exactly one bundled source commit and BUILD_ID. Rebuild the test.5 package first.'
}
if ((Get-Content -LiteralPath $SourceFiles[0].FullName -Raw).Trim() -cne $Commit) {
    throw 'Packaged source identity does not match PETROL_SOURCE_COMMIT.'
}
$BuildId = (Get-Content -LiteralPath $IdFiles[0].FullName -Raw).Trim()
$IdPattern = '^win-x64-[0-9]{8}-' + [regex]::Escape($Commit.Substring(0, 7)) + '$'
if ($BuildId -cnotmatch $IdPattern -or ($env:PETROL_BUILD_ID -and $env:PETROL_BUILD_ID -cne $BuildId)) {
    throw 'Packaged BUILD_ID does not match the x64 source commit or requested build.'
}
$ScriptText = Get-Content -LiteralPath $InstallerScript -Raw
$VersionMatch = [regex]::Match($ScriptText, '#define MyAppVersion "([0-9]+\.[0-9]+\.[0-9]+)-test\.([0-9]+)"')
if (-not $VersionMatch.Success) { throw 'Installer version must be explicitly registered.' }
$Version = $VersionMatch.Groups[1].Value + '-test.' + $VersionMatch.Groups[2].Value
$NumericVersion = $VersionMatch.Groups[1].Value + '.' + $VersionMatch.Groups[2].Value
if ($ScriptText -notmatch ('(?m)^VersionInfoVersion=' + [regex]::Escape($NumericVersion) + '\r?$')) {
    throw 'VersionInfoVersion differs from the installer test version.'
}
New-Item -ItemType Directory -Force -Path $DeliveryDir | Out-Null

$Candidates = @(@(
    (Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe'),
    (Join-Path $env:ProgramFiles 'Inno Setup 6\ISCC.exe'),
    (Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe')
) | Where-Object { $_ -and (Test-Path $_) })

if (-not $Candidates) {
    throw 'Inno Setup 6 was not found. Install JRSoftware.InnoSetup, then retry.'
}

& $Candidates[0] "/DPackageSourceDir=$PackageDir" "/DDeliveryOutputDir=$DeliveryDir" $InstallerScript
if ($LASTEXITCODE -ne 0) {
    throw "Inno Setup compilation failed with exit code $LASTEXITCODE."
}

$Installer = Join-Path $DeliveryDir "PetrolStationApp-Setup-$Version.exe"
if (-not (Test-Path $Installer)) {
    throw "Installer output was not created: $Installer"
}

$Hash = (Get-FileHash -Algorithm SHA256 $Installer).Hash.ToLowerInvariant()
Write-Host "Installer: $Installer"
Write-Host "SHA-256: $Hash"
