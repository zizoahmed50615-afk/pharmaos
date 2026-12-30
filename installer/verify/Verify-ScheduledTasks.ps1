# installer/verify/Verify-ScheduledTasks.ps1 - task ٦.١٠: the backup is produced in a window the
# machine is actually running in.
#
# WHY THIS EXISTS. The daily backup is registered at 02:00 with schtasks. A pharmacy machine is off
# at 02:00, and a daily trigger without Task Scheduler's "run the task as soon as possible after a
# missed start" skips the day silently: the device then has no backup for every closed night, and the
# only symptom is the stale-backup alert on the health screen, which says "no recent backup" and
# never says "the schedule was never going to fire". The orchestrator now applies that setting on
# first run and again on every boot (apps/desktop/src/main.ts, applyTaskSettings). This script is
# the measurement, because a setting that is only asserted in a comment is not a setting.
#
# WHAT IT CAN AND CANNOT SAY. It reads the tasks' own settings, so it says whether a missed start
# will be made up. It cannot say a backup was produced in a running window - that needs the machine
# to be switched off at the scheduled hour and booted later, and the run then observed in
# Get-ScheduledTaskInfo's LastRunTime and in %ProgramData%\PharmaOS\backups. Run it on the clean
# snapshot (task ٦.٣) after that rehearsal; before it, it reports PASS on settings and nothing about
# a backup.
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File installer\verify\Verify-ScheduledTasks.ps1
#   ... -BackupsDir 'C:\ProgramData\PharmaOS\backups'   # also report the newest backup file
#
# Exit codes: 0 = every task registered and start-when-available; 1 = at least one task failed.
param(
    [string[]]$Task = @(
        'PharmaOS-Backup',
        'PharmaOS-Compliance-Drain',
        'PharmaOS-Expiry-Sweep',
        'PharmaOS-Alerts-Evaluate'
    ),
    [string]$BackupsDir = 'C:\ProgramData\PharmaOS\backups'
)

$ErrorActionPreference = 'Stop'
$failed = 0

foreach ($name in $Task) {
    $registered = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
    if (-not $registered) {
        Write-Host "FAIL  $name : not registered at all"
        $failed++
        continue
    }
    if (-not $registered.Settings.StartWhenAvailable) {
        Write-Host ("FAIL  $name : StartWhenAvailable is false - a run missed while the machine was " +
            'off is never made up, and the schedule looks healthy while producing nothing')
        $failed++
        continue
    }
    $info = Get-ScheduledTaskInfo -TaskName $name
    Write-Host ("PASS  $name : start-when-available | last run {0} | result {1} | next {2}" -f `
            $info.LastRunTime, $info.LastTaskResult, $info.NextRunTime)
}

if (Test-Path -LiteralPath $BackupsDir) {
    $newest = Get-ChildItem -LiteralPath $BackupsDir -File -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if ($newest) {
        Write-Host ("INFO  newest backup: {0} ({1:yyyy-MM-dd HH:mm})" -f $newest.Name, $newest.LastWriteTime)
    }
    else {
        Write-Host 'INFO  no backup file in the backups directory yet'
    }
}
else {
    Write-Host "INFO  backups directory not found: $BackupsDir"
}

if ($failed -gt 0) {
    Write-Host "$failed task(s) failed"
    exit 1
}
Write-Host 'all tasks: registered, start-when-available'
exit 0
