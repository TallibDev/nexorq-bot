$ErrorActionPreference = 'Stop'
$projectDirectory = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectDirectory
$pythonExecutable = Join-Path $projectDirectory '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonExecutable)) { throw 'Run uv sync --frozen first' }
if (-not (Test-Path -LiteralPath '.superpowers\privacy\deletions.jsonl')) {
    throw 'Deletion journal missing. Follow README for first setup; never recreate a lost journal after an incident.'
}
docker compose up -d --wait
if ($LASTEXITCODE -ne 0) { throw 'PostgreSQL failed to start' }
& $pythonExecutable -m nexorq check
if ($LASTEXITCODE -ne 0) { throw 'NEXORQ configuration or PostgreSQL check failed' }
$existing = Get-CimInstance Win32_Process -Filter "name = 'python.exe'" |
    Where-Object { $_.CommandLine -match '-m nexorq (bot|worker)(\s|$)' }
if ($existing) { throw 'NEXORQ is already running. Stop the existing processes first.' }
$runtimeDirectory = Join-Path $projectDirectory '.superpowers\runtime'
New-Item -ItemType Directory -Path $runtimeDirectory -Force | Out-Null
$runStamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$services = @()
foreach ($service in @('bot', 'worker')) {
    $stdoutFile = Join-Path $runtimeDirectory "$service-$runStamp.stdout.log"
    $stderrFile = Join-Path $runtimeDirectory "$service-$runStamp.stderr.log"
    $process = Start-Process -FilePath $pythonExecutable -ArgumentList @('-m', 'nexorq', $service) `
        -WorkingDirectory $projectDirectory -WindowStyle Hidden `
        -RedirectStandardOutput $stdoutFile -RedirectStandardError $stderrFile -PassThru
    $services += [pscustomobject]@{
        service = $service; launcherPid = $process.Id; stdout = $stdoutFile; stderr = $stderrFile
        startedAt = (Get-Date).ToString('o')
    }
}
$services | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $runtimeDirectory 'processes.json') -Encoding utf8
$services | Select-Object service, launcherPid
