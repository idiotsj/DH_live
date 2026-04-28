param(
    [string]$EnvFile,
    [string]$PythonExe,
    [string]$VenvDir = ".venv_realtime",
    [switch]$SkipPip,
    [switch]$SkipImportCheck,
    [switch]$SkipRuntimeCheck
)

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = Resolve-Path (Join-Path $scriptDir "..")
. (Join-Path $scriptDir "realtime_env.ps1")

Import-RealtimeEnvFile -BasePath $repoRoot -EnvFile $EnvFile

$bootstrapPython = if ([string]::IsNullOrWhiteSpace($PythonExe)) { "python" } else { Resolve-FullPath -BasePath $repoRoot -InputPath $PythonExe }
$resolvedVenvDir = Resolve-FullPath -BasePath $repoRoot -InputPath $VenvDir
$venvPython = Join-Path $resolvedVenvDir "Scripts\python.exe"

Push-Location $repoRoot
try {
    Write-Host "Installing realtime runtime into $resolvedVenvDir" -ForegroundColor Cyan
    if (-not (Test-Path -LiteralPath $venvPython)) {
        & $bootstrapPython -m venv $resolvedVenvDir
        if ($LASTEXITCODE -ne 0) {
            exit $LASTEXITCODE
        }
    }

    if (-not $SkipPip) {
        & $venvPython -m pip install --upgrade pip setuptools wheel
        if ($LASTEXITCODE -ne 0) {
            exit $LASTEXITCODE
        }

        & $venvPython -m pip install -r requirements.txt
        if ($LASTEXITCODE -ne 0) {
            exit $LASTEXITCODE
        }

        if (Test-Path -LiteralPath (Join-Path $repoRoot "requirements_rag.txt")) {
            & $venvPython -m pip install -r requirements_rag.txt
            if ($LASTEXITCODE -ne 0) {
                exit $LASTEXITCODE
            }
        }
    }

    if (-not $SkipImportCheck) {
        @'
import importlib
modules = [
    "fastapi",
    "uvicorn",
    "openai",
    "multipart",
    "pypdf",
    "sklearn",
    "chromadb",
]
missing = []
for name in modules:
    try:
        importlib.import_module(name)
    except Exception as exc:
        missing.append((name, str(exc)))

if missing:
    raise SystemExit("Import check failed: " + "; ".join(f"{name}: {error}" for name, error in missing))

print("import-check-ok")
'@ | & $venvPython -
        if ($LASTEXITCODE -ne 0) {
            exit $LASTEXITCODE
        }
    }

    if (-not $SkipRuntimeCheck) {
        & (Join-Path $scriptDir "check_realtime_runtime.ps1") -EnvFile $EnvFile -PythonExe $venvPython
        if ($LASTEXITCODE -ne 0) {
            exit $LASTEXITCODE
        }
    }

    Write-Host "Realtime runtime install complete." -ForegroundColor Green
}
finally {
    Pop-Location
}
