# Run from anywhere. Installs into this extracted copy and runs all four checks.
# Never run it in your working project: it creates .venv, node_modules and dist.
$root = Split-Path $PSScriptRoot -Parent
$out = Join-Path $PSScriptRoot "results"
New-Item -ItemType Directory -Force $out | Out-Null
$results = @()

function Step($name, $dir, $command) {
    Write-Host "== $name"
    Push-Location (Join-Path $root $dir)
    $log = Join-Path $out "$name.log"
    $timer = [Diagnostics.Stopwatch]::StartNew()
    cmd /c "$command 2>&1" | Tee-Object $log | Out-Host
    $code = $LASTEXITCODE
    Pop-Location
    $script:results += [pscustomobject]@{ Check = $name; ExitCode = $code; Seconds = [math]::Round($timer.Elapsed.TotalSeconds, 1) }
}

Step "venv" "backend" "python -m venv .venv"
Step "pip-install" "backend" ".venv\Scripts\python.exe -m pip install -r requirements-dev.txt"
Step "npm-ci" "frontend" "npm ci"
Step "pytest" "backend" ".venv\Scripts\python.exe -m pytest -p no:cacheprovider"
Step "npm-test" "frontend" "npm test"
Step "typecheck" "frontend" "npm run typecheck"
Step "build" "frontend" "npm run build"

$results | Format-Table -AutoSize | Out-String | Tee-Object (Join-Path $out "summary.txt")
