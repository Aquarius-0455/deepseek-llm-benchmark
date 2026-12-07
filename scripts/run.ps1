param(
    [ValidateSet("smoke", "thinking", "security")]
    [string]$Mode = "smoke",

    [int]$Repeat = 1,

    [int]$Concurrency = 1,

    [switch]$SkipInstall,

    [string]$EnvFile = ".env"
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

$resolvedEnvFile = if ([IO.Path]::IsPathRooted($EnvFile)) {
    $EnvFile
} else {
    Join-Path $ProjectRoot $EnvFile
}

if (Test-Path -LiteralPath $resolvedEnvFile) {
    foreach ($line in Get-Content -LiteralPath $resolvedEnvFile -Encoding UTF8) {
        if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$') {
            $name = $Matches[1]
            $value = $Matches[2]
            $quoted = ($value.StartsWith('"') -and $value.EndsWith('"')) -or ($value.StartsWith("'") -and $value.EndsWith("'"))
            if ($value.Length -ge 2 -and $quoted) {
                $value = $value.Substring(1, $value.Length - 2)
            }
            $existing = [Environment]::GetEnvironmentVariable($name)
            if (-not [string]::IsNullOrWhiteSpace($value) -and [string]::IsNullOrWhiteSpace($existing)) {
                [Environment]::SetEnvironmentVariable($name, $value, "Process")
            }
        }
    }
}

$keyAValue = [Environment]::GetEnvironmentVariable("DEEPSEEK_API_KEY_A")
$keyBValue = [Environment]::GetEnvironmentVariable("DEEPSEEK_API_KEY_B")
$keysAreDistinct = $keyAValue -ne $keyBValue

if ($Mode -eq "security") {
    $Repeat = 3
}

$requiredKeys = @("DEEPSEEK_API_KEY_A", "DEEPSEEK_API_KEY_B")
foreach ($keyName in $requiredKeys) {
    $value = [Environment]::GetEnvironmentVariable($keyName)
    if ([string]::IsNullOrWhiteSpace($value)) {
        throw "Missing required environment variable: $keyName"
    }
}

if (-not $SkipInstall -and -not (Test-Path "node_modules")) {
    Write-Host "Installing pinned Promptfoo..."
    & npm.cmd install
    if ($LASTEXITCODE -ne 0) {
        throw "npm install failed"
    }
}

$promptfoo = Join-Path $ProjectRoot "node_modules\.bin\promptfoo.cmd"
if (-not (Test-Path -LiteralPath $promptfoo)) {
    throw "Promptfoo executable not found. Run npm install first."
}

$configByMode = @{
    smoke = "promptfooconfig.yaml"
    thinking = "promptfooconfig.thinking.yaml"
    security = "promptfooconfig.security.yaml"
}
$config = $configByMode[$Mode]
$timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
$reportBase = "reports/$Mode-$timestamp"
$jsonPath = "$reportBase.json"
$htmlPath = "$reportBase.html"
$summaryDir = "$reportBase-report"
$manifestPath = "reports/manifest-$Mode-$timestamp.json"

New-Item -ItemType Directory -Path "reports" -Force | Out-Null

$manifest = [ordered]@{
    started_at = (Get-Date).ToString("o")
    mode = $Mode
    repeat = $Repeat
    concurrency = $Concurrency
    config = $config
    node = (& node --version).Trim()
    npm = (& npm.cmd --version).Trim()
    python = (& python --version 2>&1).Trim()
    platform = [Environment]::OSVersion.VersionString
    key_a_configured = $true
    key_b_configured = $true
    keys_are_distinct = $keysAreDistinct
    json_report = $jsonPath
    html_report = $htmlPath
}
$manifest | ConvertTo-Json | Set-Content -Encoding UTF8 $manifestPath

Write-Host "Config: $config"
Write-Host "Repeat count: $Repeat"
Write-Host "Concurrency: $Concurrency"
Write-Host "Running model calls and deterministic checks..."

& $promptfoo eval `
    -c $config `
    --repeat $Repeat `
    --max-concurrency $Concurrency `
    --no-cache `
    --output $jsonPath `
    --output $htmlPath

if ($LASTEXITCODE -ne 0 -and $LASTEXITCODE -ne 100) {
    throw "Promptfoo failed with exit code $LASTEXITCODE"
}

Write-Host "Building summary report..."
$thresholdConfig = if ($Mode -eq "security") {
    "config/thresholds.security.json"
} else {
    "config/thresholds.json"
}
& python scripts/build_report.py `
    --input $jsonPath `
    --output-dir $summaryDir `
    --thresholds $thresholdConfig

if ($LASTEXITCODE -ne 0) {
    throw "Report generation failed"
}

Copy-Item -LiteralPath $jsonPath -Destination "$summaryDir/results.json" -Force
Copy-Item -LiteralPath $htmlPath -Destination "$summaryDir/results.html" -Force
Copy-Item -LiteralPath "$summaryDir/summary.md" -Destination "reports/$Mode-summary.md" -Force
Copy-Item -LiteralPath "$summaryDir/summary.csv" -Destination "reports/$Mode-summary.csv" -Force
Copy-Item -LiteralPath "$summaryDir/summary.json" -Destination "reports/$Mode-summary.json" -Force
Copy-Item -LiteralPath "$summaryDir/detailed.csv" -Destination "reports/$Mode-detailed.csv" -Force
Copy-Item -LiteralPath "$summaryDir/pairwise.csv" -Destination "reports/$Mode-pairwise.csv" -Force
Copy-Item -LiteralPath $jsonPath -Destination "reports/$Mode-latest.json" -Force
Copy-Item -LiteralPath $htmlPath -Destination "reports/$Mode-latest.html" -Force

$manifest.finished_at = (Get-Date).ToString("o")
$manifest | ConvertTo-Json | Set-Content -Encoding UTF8 $manifestPath

Write-Host ""
Write-Host "Completed."
Write-Host "HTML: $((Resolve-Path "reports/$Mode-latest.html").Path)"
Write-Host "Summary: $((Resolve-Path "reports/$Mode-summary.md").Path)"
Write-Host "Details: $((Resolve-Path "reports/$Mode-detailed.csv").Path)"
