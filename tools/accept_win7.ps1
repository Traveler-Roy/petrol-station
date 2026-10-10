# PowerShell 2-compatible, isolated acceptance of an existing EXE. No build step.
param(
    [Parameter(Mandatory=$true)][string]$Exe,
    [Parameter(Mandatory=$true)][string]$Order,
    [Parameter(Mandatory=$true)][string]$Shift,
    [Parameter(Mandatory=$true)][string]$ExpectedBuild,
    [Parameter(Mandatory=$true)][string]$ExpectedSha256,
    [Parameter(Mandatory=$true)][string]$Output,
    [string]$BusinessDate = '2026-06-25',
    [int]$Port = 18982
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Web.Extensions
$Json = New-Object System.Web.Script.Serialization.JavaScriptSerializer
$Json.MaxJsonLength = 67108864
$Os = Get-WmiObject Win32_OperatingSystem
if ($Os.Version -notlike '6.1.*') { throw 'This acceptance must run inside Windows 7, not the build host.' }
foreach ($Path in @($Exe, $Order, $Shift)) { if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { throw "Missing input: $Path" } }
$Output = [IO.Path]::GetFullPath($Output)
if (Test-Path -LiteralPath $Output) { throw 'Output must be a new directory; existing evidence will not be overwritten.' }
$Root = Join-Path $env:TEMP (('Petrol ' + [char]0x9A8C + [char]0x6536 + ' ') + [Guid]::NewGuid().ToString('N'))
$AcceptanceHome = Join-Path $Root ('data ' + [char]0x4E2D + [char]0x6587)
# -Exe 指向解压后程序文件夹内的启动器；整个文件夹复制进隔离目录，不能只拷 EXE。
$LocalAppDir = Join-Path $Root 'App'
$LocalExe = Join-Path $LocalAppDir (Split-Path -Leaf $Exe)
$Base = "http://127.0.0.1:$Port"
$StationHeader = $null
$Checks = New-Object System.Collections.ArrayList
$Process = $null
$PreviousHome = $env:PETROL_STATION_HOME
$PreviousPort = $env:PETROL_STATION_PORT
$Result = @{ schema_version=1; status='fail'; build_id=$ExpectedBuild; os=$Os.Caption; os_version=$Os.Version;
    architecture=$Os.OSArchitecture; checks=$Checks; note='API/EXE smoke only; Firefox UI and five-day customer cell comparison are separate.' }

function Hash-File([string]$Path) {
    $Stream = [IO.File]::OpenRead($Path)
    $Hash = New-Object Security.Cryptography.SHA256Managed
    try { return ([BitConverter]::ToString($Hash.ComputeHash($Stream))).Replace('-', '').ToLowerInvariant() }
    finally { $Stream.Close(); $Hash.Dispose() }
}
function Check([string]$Name, [bool]$Okay) {
    [void]$Checks.Add(@{ name=$Name; passed=$Okay })
    if (-not $Okay) { throw "Failed: $Name" }
}
function Request([string]$Method, [string]$Endpoint, $Payload, [int]$Expected=200) {
    $Request = [Net.HttpWebRequest]::Create($Base + $Endpoint)
    if ($StationHeader) { $Request.Headers.Add("X-Station", $StationHeader) }
    $Request.Method = $Method
    $Request.Timeout = 180000
    if ($null -ne $Payload) {
        $Bytes = [Text.Encoding]::UTF8.GetBytes($Json.Serialize($Payload))
        $Request.ContentType = 'application/json; charset=utf-8'
        $Request.ContentLength = $Bytes.Length
        $Stream = $Request.GetRequestStream()
        try { $Stream.Write($Bytes, 0, $Bytes.Length) } finally { $Stream.Close() }
    }
    try { $Response = $Request.GetResponse() }
    catch [Net.WebException] { if ($null -eq $_.Exception.Response) { throw }; $Response = $_.Exception.Response }
    $Reader = New-Object IO.StreamReader($Response.GetResponseStream(), [Text.Encoding]::UTF8)
    try { $Text = $Reader.ReadToEnd(); $Status = [int]$Response.StatusCode }
    finally { $Reader.Close(); $Response.Close() }
    if ($Status -ne $Expected) { throw "$Method $Endpoint expected $Expected, got $Status" }
    return $Json.DeserializeObject($Text)
}
function Upload([string]$Path, [string]$Endpoint) {
    $Boundary = '----PetrolAcceptance' + [Guid]::NewGuid().ToString('N')
    $Prefix = "--$Boundary`r`nContent-Disposition: form-data; name=`"files`"; filename=`"$([IO.Path]::GetFileName($Path))`"`r`nContent-Type: application/octet-stream`r`n`r`n"
    $Memory = New-Object IO.MemoryStream
    foreach ($Bytes in @([Text.Encoding]::UTF8.GetBytes($Prefix), [IO.File]::ReadAllBytes($Path), [Text.Encoding]::ASCII.GetBytes("`r`n--$Boundary--`r`n"))) {
        $Memory.Write($Bytes, 0, $Bytes.Length)
    }
    $Body = $Memory.ToArray(); $Memory.Close()
    $Request = [Net.HttpWebRequest]::Create($Base + $Endpoint)
    if ($StationHeader) { $Request.Headers.Add("X-Station", $StationHeader) }
    $Request.Method = 'POST'; $Request.Timeout = 180000
    $Request.ContentType = "multipart/form-data; boundary=$Boundary"; $Request.ContentLength = $Body.Length
    $Stream = $Request.GetRequestStream()
    try { $Stream.Write($Body, 0, $Body.Length) } finally { $Stream.Close() }
    $Response = $Request.GetResponse()
    $Reader = New-Object IO.StreamReader($Response.GetResponseStream(), [Text.Encoding]::UTF8)
    try { return $Json.DeserializeObject($Reader.ReadToEnd()) } finally { $Reader.Close(); $Response.Close() }
}
function Stop-OwnApp {
    # Do not taskkill by image name: other customer instances may be running.
    $Owned = @(Get-WmiObject Win32_Process | Where-Object { $_.ExecutablePath -eq $LocalExe })
    foreach ($Item in $Owned) {
        & taskkill /PID $Item.ProcessId /T /F 2>$null | Out-Null
    }
    Start-Sleep -Seconds 2
}
function Start-OwnApp {
    # The launcher scans 1000 ports and may reuse a same-build process regardless
    # of HOME. Reject an existing listener in the entire scan range before launch.
    $Listeners = [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners()
    foreach ($Listener in $Listeners) {
        if ($Listener.Port -ge $Port -and $Listener.Port -lt ($Port + 1000)) {
            throw 'A listener exists in the launcher scan range. Choose another isolated port range.'
        }
    }
    $Probe = New-Object Net.Sockets.TcpListener([Net.IPAddress]::Loopback, $Port)
    try { $Probe.Start() } finally { $Probe.Stop() }
    $env:PETROL_STATION_HOME = $AcceptanceHome; $env:PETROL_STATION_PORT = [string]$Port
    $script:Process = Start-Process -FilePath $LocalExe -WorkingDirectory $Root -PassThru
    $Deadline = (Get-Date).AddSeconds(180)
    while ((Get-Date) -lt $Deadline) {
        try {
            $Health = Request 'GET' '/api/health' $null
            if ($Health['build_id'] -eq $ExpectedBuild) { return $Health }
        } catch { }
        Start-Sleep -Milliseconds 500
    }
    throw 'Correct build did not become ready on the isolated port.'
}
try {
    New-Item -ItemType Directory -Path $Root, $AcceptanceHome, $Output | Out-Null
    Check 'artifact_hash' ((Hash-File $Exe) -eq $ExpectedSha256.ToLowerInvariant())
    $SourceDir = Split-Path -Parent $Exe
    Copy-Item -LiteralPath $SourceDir -Destination $LocalAppDir -Recurse
    $Result['exe_sha256'] = Hash-File $LocalExe
    $Result['started_at'] = (Get-Date).ToUniversalTime().ToString('o')
    $Health = Start-OwnApp
    Check 'chinese_and_space_paths_start' ($Health['build_id'] -eq $ExpectedBuild)
    Check 'isolated_database_created' (Test-Path -LiteralPath (Join-Path $AcceptanceHome 'runtime\data\petrol_station.db'))
    $Settings = Request 'GET' '/api/settings/station' $null
    $StationHeader = [Uri]::EscapeDataString([string]$Settings['settings']['active_station'])
    Check 'explicit_station_context' (-not [string]::IsNullOrEmpty($StationHeader))
    $null = Upload $Order '/api/orders/import'
    $null = Request 'GET' "/api/business-days/$BusinessDate" $null
    $null = Request 'POST' '/api/reports/generate' @{ business_date=$BusinessDate; mode='formal' } 409
    Check 'formal_gate_before_shift' $true
    $null = Upload $Shift '/api/shift-reports/import'
    $null = Request 'POST' "/api/business-days/$BusinessDate/confirm-shift-report" @{ confirmed_by='isolated-acceptance' }
    $null = Request 'PUT' "/api/business-days/$BusinessDate/supplements/non_oil" @{ data=@{cash_amount=12.34; payment_method='test'; manual_confirmed=$true}; recorded_by='synthetic-test-input' }
    $Preview = Request 'GET' "/api/business-days/$BusinessDate/report-preview" $null
    Check 'three_preview_models' ($Preview.ContainsKey('sales') -and $Preview.ContainsKey('payment') -and $Preview.ContainsKey('handover'))
    $Formal = Request 'POST' '/api/reports/generate' @{ business_date=$BusinessDate; mode='formal' }
    Check 'formal_three_files_with_missing_input' ($Formal['files'].Count -eq 3)
    $Downloads = @{}
    $Web = New-Object Net.WebClient
    $Web.Headers.Add("X-Station", $StationHeader)
    try {
        foreach ($Item in $Formal['files']) {
            $Target = Join-Path $Output ($Item['type'] + '.xlsx')
            $Web.DownloadFile($Base + $Item['download_url'], $Target)
            $Bytes = [IO.File]::ReadAllBytes($Target)
            Check ('xlsx_zip_signature_' + $Item['type']) ($Bytes.Length -gt 4 -and $Bytes[0] -eq 80 -and $Bytes[1] -eq 75)
            $Downloads[$Item['type']] = @{ url=$Item['download_url']; sha256=(Hash-File $Target) }
        }
        Stop-OwnApp
        $Health = Start-OwnApp
        $Restored = Request 'GET' "/api/business-days/$BusinessDate/report-preview" $null
        Check 'restart_confirmation' ($Restored['business_day_status'] -eq 'confirmed')
        Check 'restart_supplement' ($Restored['supplements']['non_oil']['data']['cash_amount'] -eq 12.34)
        foreach ($Name in $Downloads.Keys) {
            $Target = Join-Path $Output ($Name + '-restart.xlsx')
            $Web.DownloadFile($Base + $Downloads[$Name]['url'], $Target)
            Check ('restart_report_hash_' + $Name) ((Hash-File $Target) -eq $Downloads[$Name]['sha256'])
        }
    } finally { $Web.Dispose() }
    $Result['status'] = 'pass'
    $Result['report_hashes'] = $Downloads
} catch {
    $Result['error'] = $_.Exception.Message
} finally {
    Stop-OwnApp
    $env:PETROL_STATION_HOME = $PreviousHome; $env:PETROL_STATION_PORT = $PreviousPort
    $Result['finished_at'] = (Get-Date).ToUniversalTime().ToString('o')
    if (Test-Path -LiteralPath $Output) {
        [IO.File]::WriteAllText((Join-Path $Output 'result.json'), $Json.Serialize($Result), [Text.Encoding]::UTF8)
    }
}
if ($Result['status'] -ne 'pass') { throw $Result['error'] }
