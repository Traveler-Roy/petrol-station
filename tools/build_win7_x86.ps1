$ErrorActionPreference = 'Stop'

$Root = Split-Path -Parent $PSScriptRoot

function Invoke-CheckedPython {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Exe,
        [Parameter(Mandatory = $true)]
        [string[]]$Arguments
    )

    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Python command failed with exit code ${LASTEXITCODE}: $Exe"
    }
}

if ($env:PYTHON38_X86) {
    $SourcePython = $env:PYTHON38_X86
} else {
    $SourcePython = 'C:\Python38-32\python.exe'
}

if (-not (Test-Path -LiteralPath $SourcePython -PathType Leaf)) {
    throw "Python 3.8 x86 executable not found: $SourcePython. Set PYTHON38_X86 or install C:\Python38-32\python.exe."
}

# Explicit exit conditions remain active when Python runs with PYTHONOPTIMIZE.
$ArchitectureCheck = "import sys, struct; version_ok = sys.version_info[:2] == (3, 8); pointer_ok = struct.calcsize('P') == 4; sys.exit('Win7 x86 build requires Python 3.8; got {}.{}'.format(*sys.version_info[:2])) if not version_ok else None; sys.exit('Win7 x86 build requires a 32-bit Python interpreter') if not pointer_ok else None"
Invoke-CheckedPython -Exe $SourcePython -Arguments @('-c', $ArchitectureCheck)

if ($env:WIN7_X86_VENV) {
    $Venv = $env:WIN7_X86_VENV
} elseif ($Root.StartsWith('\\')) {
    # Python 3.8 venvs created on UNC shares can omit Lib\site-packages from
    # sys.path. Keep the interpreter environment on a local Windows volume.
    if (-not $env:LOCALAPPDATA) {
        throw 'LOCALAPPDATA is required when building from a UNC project path. Set WIN7_X86_VENV to a local path.'
    }
    $Venv = Join-Path -Path $env:LOCALAPPDATA -ChildPath 'PetrolStationBuild\win7-x86-venv'
} else {
    $Venv = Join-Path -Path $Root -ChildPath '.win7-x86'
}
$VenvPython = Join-Path -Path (Join-Path -Path $Venv -ChildPath 'Scripts') -ChildPath 'python.exe'
if (-not (Test-Path -LiteralPath $VenvPython -PathType Leaf)) {
    Invoke-CheckedPython -Exe $SourcePython -Arguments @('-m', 'venv', $Venv)
}

if (-not (Test-Path -LiteralPath $VenvPython -PathType Leaf)) {
    throw "Virtual environment Python was not created: $VenvPython"
}

Invoke-CheckedPython -Exe $VenvPython -Arguments @('-c', $ArchitectureCheck)

$CompileTargets = @(
    (Join-Path -Path $Root -ChildPath 'desktop_launcher.py'),
    (Join-Path -Path $Root -ChildPath 'run_server.py'),
    (Join-Path -Path $Root -ChildPath 'build_exe.py'),
    (Join-Path -Path $Root -ChildPath 'build_win7_x86.py'),
    (Join-Path -Path $Root -ChildPath 'src')
)
Invoke-CheckedPython -Exe $VenvPython -Arguments (@('-m', 'compileall', '-q') + $CompileTargets)

Invoke-CheckedPython -Exe $VenvPython -Arguments @('-m', 'pip', 'install', '--upgrade', 'pip==24.0')
$Requirements = Join-Path -Path $Root -ChildPath 'requirements-win7-x86.txt'
Invoke-CheckedPython -Exe $VenvPython -Arguments @('-m', 'pip', 'install', '-r', $Requirements)

$env:PYTHONPATH = Join-Path -Path $Root -ChildPath 'src'
$ImportSmoke = "import sys, struct, pandas, numpy, fastapi, uvicorn; from petrol_station_app.app import app; pointer_ok = struct.calcsize('P') == 4; pandas_ok = pandas.__version__ == '2.0.3'; numpy_ok = numpy.__version__ == '1.24.4'; routes_ok = bool(app.routes); sys.exit('Import smoke requires a 32-bit Python interpreter') if not pointer_ok else None; sys.exit('Import smoke requires pandas 2.0.3; got {}'.format(pandas.__version__)) if not pandas_ok else None; sys.exit('Import smoke requires numpy 1.24.4; got {}'.format(numpy.__version__)) if not numpy_ok else None; sys.exit('Import smoke requires application routes') if not routes_ok else None; print('pandas={}, numpy={}, routes={}'.format(pandas.__version__, numpy.__version__, len(app.routes)))"
Invoke-CheckedPython -Exe $VenvPython -Arguments @('-c', $ImportSmoke)

$BuildScript = Join-Path -Path $Root -ChildPath 'tools\build_win7_local_output.py'
Invoke-CheckedPython -Exe $VenvPython -Arguments @($BuildScript)
