param(
    [string]$DestinationRoot = ".\dist",
    [string]$BundleName = "dh_live_realtime_trial",
    [switch]$SkipArchive
)

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = Resolve-Path (Join-Path $scriptDir "..")
. (Join-Path $scriptDir "realtime_env.ps1")

$resolvedDestinationRoot = Resolve-FullPath -BasePath $repoRoot -InputPath $DestinationRoot
$bundleRoot = Join-Path $resolvedDestinationRoot $BundleName
$archivePath = Join-Path $resolvedDestinationRoot "$BundleName.zip"

if (-not (Test-Path -LiteralPath $resolvedDestinationRoot)) {
    New-Item -ItemType Directory -Path $resolvedDestinationRoot | Out-Null
}

if (Test-Path -LiteralPath $bundleRoot) {
    $resolvedBundleRoot = [System.IO.Path]::GetFullPath($bundleRoot)
    $resolvedDestinationRoot = [System.IO.Path]::GetFullPath($resolvedDestinationRoot)
    if (-not $resolvedBundleRoot.StartsWith($resolvedDestinationRoot)) {
        throw "Refusing to clear bundle target outside destination root: $resolvedBundleRoot"
    }
    Remove-Item -LiteralPath $resolvedBundleRoot -Recurse -Force
}

New-Item -ItemType Directory -Path $bundleRoot | Out-Null

$copyItems = @(
    ".env.example",
    "README.md",
    "docs",
    "requirements.txt",
    "requirements_rag.txt",
    "web_demo",
    "scripts",
    "tests"
)

foreach ($item in $copyItems) {
    $sourcePath = Join-Path $repoRoot $item
    if (Test-Path -LiteralPath $sourcePath) {
        Copy-Item -LiteralPath $sourcePath -Destination $bundleRoot -Recurse -Force
    }
}

foreach ($dirName in @("models", "kb_data", "runtime_logs")) {
    $targetDir = Join-Path $bundleRoot $dirName
    if (-not (Test-Path -LiteralPath $targetDir)) {
        New-Item -ItemType Directory -Path $targetDir | Out-Null
    }
}

$modelsPlaceholder = Join-Path $bundleRoot "models\README.txt"
@"
将本地语音模型解压到此目录后，再运行 scripts\check_realtime_runtime.ps1。

默认需要：
- sherpa-onnx-streaming-zipformer-bilingual-zh-en-2023-02-20
- sherpa-onnx-vits-zh-ll
"@ | Set-Content -LiteralPath $modelsPlaceholder -Encoding UTF8

if (-not $SkipArchive) {
    if (Test-Path -LiteralPath $archivePath) {
        Remove-Item -LiteralPath $archivePath -Force
    }
    Compress-Archive -Path (Join-Path $bundleRoot "*") -DestinationPath $archivePath
}

Write-Host "Bundle directory: $bundleRoot" -ForegroundColor Green
if (-not $SkipArchive) {
    Write-Host "Bundle archive:   $archivePath" -ForegroundColor Green
}
