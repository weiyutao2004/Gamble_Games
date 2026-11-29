# Production launcher. Serve HTTPS through a reverse proxy as described in README.md.
param([switch]$Lan, [int]$Port = 5000, [int]$Threads = 4)
$scriptDir = Split-Path -Parent $PSCommandPath
if ($scriptDir) { Set-Location $scriptDir }
$venvPy = Join-Path $scriptDir ".venv\Scripts\python.exe"
$python = if (Test-Path $venvPy) { $venvPy } else { "python" }
& $python -c "import flask, waitress" 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) { & $python -m pip install -r requirements-prod.txt; if ($LASTEXITCODE -ne 0) { exit 1 } }
$bindHost = if ($Lan) { "0.0.0.0" } else { "127.0.0.1" }
& $python serve.py --host $bindHost --port $Port --threads $Threads
exit $LASTEXITCODE
