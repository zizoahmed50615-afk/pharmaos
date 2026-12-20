# installer/uninstall-steps.ps1 - stop components, drop scheduled tasks.
# DATA (pgdata/backups) is preserved - a data wipe is a separate manual action.
#
# Every command's exit code is recorded, and an exception exits non-zero so
# installer.nsh can tell the user. A missing scheduled task or an already-stopped
# database is not a failure of the uninstall, so those stay non-fatal and are
# logged rather than escalated: a machine must always be able to remove the
# product.
$ErrorActionPreference = 'Stop'

$data = Join-Path $env:PROGRAMDATA 'PharmaOS'
$logDir = Join-Path $data 'logs'
$statusPath = Join-Path $logDir 'uninstall-status.txt'
$transcriptPath = Join-Path $logDir ("uninstall-{0}.log" -f (Get-Date -Format 'yyyyMMdd-HHmmss'))

function Write-Status([string]$text) {
    try {
        New-Item -ItemType Directory -Force -Path $logDir | Out-Null
        "$(Get-Date -Format o) $text" | Add-Content -Path $statusPath -Encoding UTF8
    } catch { }
}

try { Start-Transcript -Path $transcriptPath -Force | Out-Null } catch { }

$step = 'start'
$code = 0
try {
    $step = 'stop-running-processes'
    Write-Status "step=$step"
    Stop-Process -Name pharmaos-api -Force -ErrorAction SilentlyContinue
    # NOT "Stop-Process -Name node": that kills every Node process on the machine.
    # On the build machine it kills the CI runner itself; on a pharmacy's machine it
    # kills whatever else the pharmacist has open. The product's own web server is
    # node.exe out of the install folder, and that is the only one this may touch.
    # Win32_Process, not Get-Process: the uninstaller's powershell.exe is 32-bit and
    # cannot read the path of a 64-bit process.
    $productRoot = $env:ProgramW6432
    if (-not $productRoot) { $productRoot = $env:PROGRAMFILES }
    $installRoot = Join-Path $productRoot 'PharmaOS'
    $installRoot = $installRoot.TrimEnd('\') + '\'
    $ours = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
            $_.ProcessId -ne $PID -and $_.ExecutablePath -and
            $_.ExecutablePath.StartsWith($installRoot, [System.StringComparison]::OrdinalIgnoreCase)
        })
    foreach ($process in $ours) {
        Stop-Process -Id $process.ProcessId -Force -ErrorAction SilentlyContinue
        Write-Status ("stopped {0} pid {1} ({2})" -f $process.Name, $process.ProcessId, $process.ExecutablePath)
    }
    if (@($ours).Count -eq 0) { Write-Status "nothing was running out of $installRoot" }

    $step = 'stop-postgres'
    Write-Status "step=$step"
    $pgData = Join-Path $data 'pgdata'
    # ProgramW6432, not PROGRAMFILES: from a 32-bit NSIS process the latter is
    # "C:\Program Files (x86)", where the product is not installed, so this lookup
    # silently failed and PostgreSQL was never stopped on an uninstall or an
    # upgrade. The same defect as install-steps.ps1, found while checking that an
    # upgrade preserves the licence.
    $productRoot = $env:ProgramW6432
    if (-not $productRoot) { $productRoot = $env:PROGRAMFILES }
    $pgCtl = Join-Path $productRoot 'PharmaOS\resources\pg\bin\pg_ctl.exe'
    if ((Test-Path $pgCtl) -and (Test-Path (Join-Path $pgData 'postmaster.pid'))) {
        & $pgCtl -D $pgData stop -m fast | Out-Null
        Write-Status "pg_ctl stop exited $LASTEXITCODE"
    }

    $step = 'delete-scheduled-tasks'
    Write-Status "step=$step"
    foreach ($task in @('PharmaOS-Backup', 'PharmaOS-Compliance-Drain', 'PharmaOS-Expiry-Sweep', 'PharmaOS-Alerts-Evaluate')) {
        schtasks /Delete /F /TN $task | Out-Null
        Write-Status "schtasks /Delete $task exited $LASTEXITCODE"
    }

    $step = 'done'
    Write-Status "step=$step"
} catch {
    Write-Status ("step={0} FAILED: {1}" -f $step, $_.Exception.Message)
    Write-Host "uninstall-steps failed at ${step}: $($_.Exception.Message)"
    $code = 1
}

try { Stop-Transcript | Out-Null } catch { }
exit $code
