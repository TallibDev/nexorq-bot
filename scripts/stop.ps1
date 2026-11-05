$ErrorActionPreference = 'Stop'
$projectDirectory = Split-Path -Parent $PSScriptRoot
$manifestPath = Join-Path $projectDirectory '.superpowers\runtime\processes.json'
if (-not (Test-Path -LiteralPath $manifestPath)) { Write-Output 'No saved NEXORQ processes'; return }
$services = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
$expectedPython = Join-Path $projectDirectory '.venv\Scripts\python.exe'
foreach ($service in $services) {
    if ($service.service -notin @('bot', 'worker')) { throw 'Invalid process manifest' }
    $launcher = Get-CimInstance Win32_Process -Filter "ProcessId = $([int]$service.launcherPid)"
    if (-not $launcher) { continue }
    if ($launcher.ExecutablePath -ne $expectedPython -or
        $launcher.CommandLine -notmatch "-m nexorq $($service.service)(\s|$)") {
        throw 'Saved PID now belongs to another process; not stopping it'
    }
    $children = Get-CimInstance Win32_Process -Filter "ParentProcessId = $([int]$service.launcherPid)" |
        Where-Object { $_.CommandLine -match "-m nexorq $($service.service)(\s|$)" }
    foreach ($child in $children) { Stop-Process -Id $child.ProcessId -ErrorAction SilentlyContinue }
    Stop-Process -Id $launcher.ProcessId -ErrorAction SilentlyContinue
    Write-Output "$($service.service) stopped"
}
# PostgreSQL is retained. Forced process termination is reconciled by queue recovery:
# stale sending -> unknown, never blind retry.
