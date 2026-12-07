param(
    [switch]$SkipInstall
)

$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $ProjectRoot

$env:PROMPTFOO_CONFIG_DIR = Join-Path $ProjectRoot ".promptfoo"
$env:PROMPTFOO_CACHE_PATH = Join-Path $ProjectRoot ".promptfoo-cache"
$env:PROMPTFOO_DISABLE_TELEMETRY = "1"
$env:npm_config_cache = Join-Path $ProjectRoot ".npm-cache"
New-Item -ItemType Directory -Path $env:PROMPTFOO_CONFIG_DIR -Force | Out-Null
New-Item -ItemType Directory -Path $env:PROMPTFOO_CACHE_PATH -Force | Out-Null
New-Item -ItemType Directory -Path $env:npm_config_cache -Force | Out-Null

if (-not $SkipInstall -and -not (Test-Path "node_modules")) {
    & npm.cmd install
    if ($LASTEXITCODE -ne 0) {
        throw "npm install failed"
    }
}

& npm.cmd test
if ($LASTEXITCODE -ne 0) {
    throw "Scorer and report tests failed"
}

& python scripts/check_no_secret_leaks.py
if ($LASTEXITCODE -ne 0) {
    throw "Secret leak check failed"
}

$promptfoo = Join-Path $ProjectRoot "node_modules\.bin\promptfoo.cmd"
& $promptfoo validate config `
    -c promptfooconfig.yaml promptfooconfig.thinking.yaml promptfooconfig.security.yaml
if ($LASTEXITCODE -ne 0) {
    throw "Promptfoo configuration validation failed"
}

Write-Host "All local checks passed. No model API calls were made."
