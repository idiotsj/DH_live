param(
    [string]$EnvFile,
    [string]$PythonExe,
    [string]$ModelsRoot,
    [string]$DemoLlmMode,
    [string]$AsrBackend,
    [string]$TtsBackend,
    [string]$CloudAsrUrl,
    [string]$CloudTtsUrl,
    [string]$DbPath,
    [string]$LogDir,
    [int]$Port = 8888
)

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = Resolve-Path (Join-Path $scriptDir "..")
. (Join-Path $scriptDir "realtime_env.ps1")

Import-RealtimeEnvFile -BasePath $repoRoot -EnvFile $EnvFile

Set-ScopedEnvValue -Name "MODELS_ROOT" -IsBound $PSBoundParameters.ContainsKey("ModelsRoot") -Value $ModelsRoot -DefaultValue ".\models" -ResolveAsPath -BasePath $repoRoot
Set-ScopedEnvValue -Name "DEMO_LLM_MODE" -IsBound $PSBoundParameters.ContainsKey("DemoLlmMode") -Value $DemoLlmMode -DefaultValue "auto"
Set-ScopedEnvValue -Name "ASR_BACKEND" -IsBound $PSBoundParameters.ContainsKey("AsrBackend") -Value $AsrBackend -DefaultValue "auto"
Set-ScopedEnvValue -Name "TTS_BACKEND" -IsBound $PSBoundParameters.ContainsKey("TtsBackend") -Value $TtsBackend -DefaultValue "auto"
Set-ScopedEnvValue -Name "CLOUD_ASR_URL" -IsBound $PSBoundParameters.ContainsKey("CloudAsrUrl") -Value $CloudAsrUrl
Set-ScopedEnvValue -Name "CLOUD_TTS_URL" -IsBound $PSBoundParameters.ContainsKey("CloudTtsUrl") -Value $CloudTtsUrl
Set-ScopedEnvValue -Name "DB_PATH" -IsBound $PSBoundParameters.ContainsKey("DbPath") -Value $DbPath -DefaultValue ".\demo.sqlite3" -ResolveAsPath -BasePath $repoRoot
Set-ScopedEnvValue -Name "RUNTIME_LOG_DIR" -IsBound $PSBoundParameters.ContainsKey("LogDir") -Value $LogDir -DefaultValue ".\runtime_logs" -ResolveAsPath -BasePath $repoRoot

$pythonCommand = Resolve-RealtimePython -RepoRoot $repoRoot -PythonExe $PythonExe
$demoUrl = "http://localhost:$Port/static/MiniLive_RealTime.html"

Push-Location $repoRoot
try {
    Write-Host "Starting realtime demo from $repoRoot" -ForegroundColor Cyan
    Write-Host "Python=$pythonCommand" -ForegroundColor DarkGray
    Write-Host "MODELS_ROOT=$env:MODELS_ROOT" -ForegroundColor DarkGray
    Write-Host "DB_PATH=$env:DB_PATH" -ForegroundColor DarkGray
    Write-Host "RUNTIME_LOG_DIR=$env:RUNTIME_LOG_DIR" -ForegroundColor DarkGray
    Write-Host "Open $demoUrl after the server is ready." -ForegroundColor Green
    & $pythonCommand web_demo/server_realtime.py --port $Port
    if ($LASTEXITCODE -ne 0) {
        exit $LASTEXITCODE
    }
}
finally {
    Pop-Location
}
