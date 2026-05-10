param(
    [string]$EnvFile,
    [string]$PythonExe,
    [string]$PublicBaseUrl,
    [string]$DialogApiUrl,
    [string]$AsrWsUrl,
    [string]$LlmProvider,
    [string]$ZhipuApiKey,
    [string]$ZhipuBaseUrl,
    [string]$ZhipuModel,
    [string]$LlmApiKey,
    [string]$LlmBaseUrl,
    [string]$LlmModel,
    [string]$ModelsRoot,
    [string]$DemoLlmMode,
    [string]$AsrBackend,
    [string]$TtsBackend,
    [string]$CloudAsrUrl,
    [string]$CloudTtsUrl,
    [string]$ZhipuTtsApiKey,
    [string]$ZhipuTtsBaseUrl,
    [string]$ZhipuTtsModel,
    [string]$TtsApiKey,
    [string]$TtsBaseUrl,
    [string]$TtsModel,
    [string]$DbPath,
    [string]$LogDir,
    [int]$Port = 8888
)

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = Resolve-Path (Join-Path $scriptDir "..")
. (Join-Path $scriptDir "realtime_env.ps1")

Import-RealtimeEnvFile -BasePath $repoRoot -EnvFile $EnvFile

Set-ScopedEnvValue -Name "PUBLIC_BASE_URL" -IsBound $PSBoundParameters.ContainsKey("PublicBaseUrl") -Value $PublicBaseUrl
Set-ScopedEnvValue -Name "DIALOG_API_URL" -IsBound $PSBoundParameters.ContainsKey("DialogApiUrl") -Value $DialogApiUrl
Set-ScopedEnvValue -Name "ASR_WS_URL" -IsBound $PSBoundParameters.ContainsKey("AsrWsUrl") -Value $AsrWsUrl
Set-ScopedEnvValue -Name "LLM_PROVIDER" -IsBound $PSBoundParameters.ContainsKey("LlmProvider") -Value $LlmProvider -DefaultValue "auto"
Set-ScopedEnvValue -Name "ZHIPU_API_KEY" -IsBound $PSBoundParameters.ContainsKey("ZhipuApiKey") -Value $ZhipuApiKey
Set-ScopedEnvValue -Name "ZHIPU_BASE_URL" -IsBound $PSBoundParameters.ContainsKey("ZhipuBaseUrl") -Value $ZhipuBaseUrl
Set-ScopedEnvValue -Name "ZHIPU_MODEL" -IsBound $PSBoundParameters.ContainsKey("ZhipuModel") -Value $ZhipuModel
Set-ScopedEnvValue -Name "LLM_API_KEY" -IsBound $PSBoundParameters.ContainsKey("LlmApiKey") -Value $LlmApiKey
Set-ScopedEnvValue -Name "LLM_BASE_URL" -IsBound $PSBoundParameters.ContainsKey("LlmBaseUrl") -Value $LlmBaseUrl
Set-ScopedEnvValue -Name "LLM_MODEL" -IsBound $PSBoundParameters.ContainsKey("LlmModel") -Value $LlmModel
Set-ScopedEnvValue -Name "MODELS_ROOT" -IsBound $PSBoundParameters.ContainsKey("ModelsRoot") -Value $ModelsRoot -DefaultValue ".\models" -ResolveAsPath -BasePath $repoRoot
Set-ScopedEnvValue -Name "DEMO_LLM_MODE" -IsBound $PSBoundParameters.ContainsKey("DemoLlmMode") -Value $DemoLlmMode -DefaultValue "auto"
Set-ScopedEnvValue -Name "ASR_BACKEND" -IsBound $PSBoundParameters.ContainsKey("AsrBackend") -Value $AsrBackend -DefaultValue "auto"
Set-ScopedEnvValue -Name "TTS_BACKEND" -IsBound $PSBoundParameters.ContainsKey("TtsBackend") -Value $TtsBackend -DefaultValue "auto"
Set-ScopedEnvValue -Name "CLOUD_ASR_URL" -IsBound $PSBoundParameters.ContainsKey("CloudAsrUrl") -Value $CloudAsrUrl
Set-ScopedEnvValue -Name "CLOUD_TTS_URL" -IsBound $PSBoundParameters.ContainsKey("CloudTtsUrl") -Value $CloudTtsUrl
Set-ScopedEnvValue -Name "ZHIPU_TTS_API_KEY" -IsBound $PSBoundParameters.ContainsKey("ZhipuTtsApiKey") -Value $ZhipuTtsApiKey
Set-ScopedEnvValue -Name "ZHIPU_TTS_BASE_URL" -IsBound $PSBoundParameters.ContainsKey("ZhipuTtsBaseUrl") -Value $ZhipuTtsBaseUrl
Set-ScopedEnvValue -Name "ZHIPU_TTS_MODEL" -IsBound $PSBoundParameters.ContainsKey("ZhipuTtsModel") -Value $ZhipuTtsModel
Set-ScopedEnvValue -Name "TTS_API_KEY" -IsBound $PSBoundParameters.ContainsKey("TtsApiKey") -Value $TtsApiKey
Set-ScopedEnvValue -Name "TTS_BASE_URL" -IsBound $PSBoundParameters.ContainsKey("TtsBaseUrl") -Value $TtsBaseUrl
Set-ScopedEnvValue -Name "TTS_MODEL" -IsBound $PSBoundParameters.ContainsKey("TtsModel") -Value $TtsModel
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
