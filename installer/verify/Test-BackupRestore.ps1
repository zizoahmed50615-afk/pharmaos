# Test-BackupRestore.ps1 - does a backup made on THIS machine restore on THIS machine?
#
# WHY THIS EXISTS, AND WHAT IT IS NOT. `installer-windows.yml` is the gate that drives a backup, a
# restore into a fresh database and the arithmetic that proves the restored data is the data that was
# sold - and it has never run. The backup/restore machinery is proved in CI against a cluster the gate
# built itself (apps/api/tests/test_backup_restore_cluster.py), but nothing has ever restored a backup
# produced by an INSTALLED product on Windows.
#
# This script proves the machinery underneath the button: pg_dump and pg_restore on a real Windows
# install, the paths, the service account, the key envelope and the encoding. It does NOT prove the
# API route a pharmacist clicks (POST /api/v1/system/backup/create and /restore), because both answer
# 403 on a device with no licence - the licence gate refuses every business route until activation,
# and restore stays blocked even in READ_ONLY because it rewrites state.
#
# So it drives the CLI, which takes no licence: `backup create`, `backup restore` (staging -> verify
# -> promote, backup_service.restore_to_cluster). The marker data is written and re-read THROUGH the
# product's own commands, not through psql, so the check needs no database password of its own.
param(
    [string]$InstallRoot = "",
    [int]$PgPort = 5433,
    [int]$StagingPort = 55433
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Say($text) { Write-Host $text }
function Fail($text) { Write-Host "FAIL  $text"; exit 1 }
function Ok($text) { Write-Host "PASS  $text" }

# A NATIVE COMMAND'S STDERR IS NOT A TERMINATING ERROR, and under `$ErrorActionPreference = 'Stop'`
# PowerShell 5.1 makes it one: the first line a tool writes to stderr throws a NativeCommandError and
# the script dies before it can print the output or read the exit code. That is how the first run of
# this drill failed - not in the backup, in the harness: `backup create` wrote its own diagnostic to
# stderr and the script stopped before it said what it was. Every native call goes through here, which
# keeps 'Continue' scoped to the call and returns the output and the exit code together.
function Invoke-Native {
    param([string]$Exe, [string[]]$Arguments = @())
    $ErrorActionPreference = 'Continue'
    $out = & $Exe @Arguments 2>&1
    $code = $LASTEXITCODE
    [pscustomobject]@{ Output = @($out); ExitCode = $code }
}

# AND A COMMAND THAT DETACHES A POSTMASTER MUST NOT BE GIVEN A PIPE AT ALL. install-steps.ps1:96-99
# already carries this lesson - "No pipe: pg_ctl is the binary that detaches a postmaster, and a pipe on
# its output is a handle a child can hold open" - and this drill hung for fifteen minutes on run
# 52706507726 because Invoke-Native gave `pg_ctl start` exactly that pipe: the postmaster inherited the
# write end, the pipeline never saw end-of-stream, and PowerShell waited on a process that had already
# done its job. So anything that leaves a server running behind it (pg_ctl start/stop, and
# `backup restore`, which promotes a cluster and starts it) goes through here: no redirection, no
# assignment, output straight to the job log, and the exit code read from $LASTEXITCODE.
function Invoke-NativeDetaching {
    param([string]$Exe, [string[]]$Arguments = @())
    $ErrorActionPreference = 'Continue'
    & $Exe @Arguments
    [pscustomobject]@{ Output = @(); ExitCode = $LASTEXITCODE }
}

$Root = if ($InstallRoot) { $InstallRoot } else { Join-Path $env:ProgramFiles 'PharmaOS' }
$ApiExe = Join-Path $Root 'resources\api\pharmaos-api.exe'
$PgBin = Join-Path $Root 'resources\pg\bin'
if (-not (Test-Path $ApiExe)) { Fail "no installed API at $ApiExe - install the artifact first" }
if (-not (Test-Path (Join-Path $PgBin 'initdb.exe'))) { Fail "no bundled PostgreSQL at $PgBin" }

$DataDir = Join-Path $env:ProgramData 'PharmaOS'
$PgData = Join-Path $DataDir 'pgdata'
$PgLog = Join-Path $DataDir 'logs\pg.log'
New-Item -ItemType Directory -Force -Path (Join-Path $DataDir 'logs') | Out-Null

# The device's own environment: production paths, the bundled server, and the ports this script uses.
$env:PHARMAOS_ENV = 'production'
$env:PG_BIN_DIR = $PgBin
$env:DB_PORT = "$PgPort"
$env:PATH = "$env:SystemRoot\System32;$env:SystemRoot;$PgBin"

Get-Process pharmaos-api -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue

# ---------------------------------------------------------------- 1. a device with a schema
Say "=== 1. provision, start, migrate ==="
$deviceInit = Invoke-Native $ApiExe @('device-init')
$deviceInit.Output | ForEach-Object { Write-Host "  $_" }
if ($deviceInit.ExitCode -ne 0 -and $deviceInit.ExitCode -ne 1) { Fail "device-init exited $($deviceInit.ExitCode)" }
if (-not (Test-Path -LiteralPath (Join-Path $PgData 'PG_VERSION'))) { Fail "no cluster after device-init" }

$pgCtl = Join-Path $PgBin 'pg_ctl.exe'
$status = Invoke-Native $pgCtl @('-D', $PgData, 'status')
if ($status.ExitCode -ne 0) {
    $started = Invoke-NativeDetaching $pgCtl @('-D', $PgData, '-w', '-t', '60', 'start', '-l', $PgLog)
    if ($started.ExitCode -ne 0) { Fail "pg_ctl start exited $($started.ExitCode) (log: $PgLog)" }
}
$ready = Invoke-Native (Join-Path $PgBin 'pg_isready.exe') @('-h', '127.0.0.1', '-p', "$PgPort", '-t', '10')
$ready.Output | ForEach-Object { Write-Host "  $_" }
if ($ready.ExitCode -ne 0) { Fail "the cluster does not answer pg_isready on $PgPort" }
Ok "the cluster is running on $PgPort"

$migrate = Invoke-Native $ApiExe @('migrate')
$migrate.Output | ForEach-Object { Write-Host "  $_" }
if ($migrate.ExitCode -ne 0) { Fail "migrate exited $($migrate.ExitCode)" }
$preflightRun = Invoke-Native $ApiExe @('migrate', '--preflight-only')
if ($preflightRun.ExitCode -ne 0) { Fail "migrate --preflight-only exited $($preflightRun.ExitCode)" }
$preflight = ($preflightRun.Output -join "`n") | ConvertFrom-Json
if (-not $preflight.database_reachable) { Fail "the database is not reachable after migrate" }
$appliedBefore = [int]$preflight.applied_count
if ($appliedBefore -le 0) { Fail "the schema holds no migrations (applied_count=$appliedBefore)" }
Ok "the schema is at this build's version (applied=$appliedBefore, pending=$(@($preflight.pending).Count))"

# ---------------------------------------------------------------- 2. data that must survive
Say "=== 2. write data through the product ==="
# A branch and a demo medication, written by the product's own commands, so what the restore has to
# bring back is data rather than a schema version.
$bytes = New-Object byte[] 18
[System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
$env:PHARMAOS_ADMIN_PASSWORD = 'Drill' + ([Convert]::ToBase64String($bytes) -replace '[^A-Za-z0-9]', '') + '!Aa1'
$admin = Invoke-Native $ApiExe @('bootstrap-admin', '--username', 'drill-owner', '--full-name', 'Backup Drill')
$admin.Output | ForEach-Object { Write-Host "  $_" }
if ($admin.ExitCode -ne 0) { Say "  (bootstrap-admin exited $($admin.ExitCode) - a device may already have an owner)" }
$branch = Invoke-Native $ApiExe @('bootstrap-branch', '--name', 'Backup-Drill')
$branch.Output | ForEach-Object { Write-Host "  $_" }
if ($branch.ExitCode -ne 0) { Say "  (bootstrap-branch exited $($branch.ExitCode) - the branch may already exist)" }
$demo = Invoke-Native $ApiExe @('skeleton-demo-data')
$demo.Output | ForEach-Object { Write-Host "  $_" }
if ($demo.ExitCode -ne 0) { Say "  (skeleton-demo-data exited $($demo.ExitCode))" }
Remove-Item Env:PHARMAOS_ADMIN_PASSWORD -ErrorAction SilentlyContinue

# ---------------------------------------------------------------- 3. back up
Say "=== 3. backup create ==="
$backup = Invoke-Native $ApiExe @('backup', 'create')
$backup.Output | ForEach-Object { Write-Host "  $_" }
if ($backup.ExitCode -ne 0) {
    Fail ("backup create exited {0}; its own words are above{1}" -f $backup.ExitCode,
        $(if (@($backup.Output | Where-Object { "$_" -match 'backup failed: ' }).Count -gt 0) { "" } else { " (the CLI printed no reason - see cli.py:_backup_create)" }))
}
$backupLine = @($backup.Output | Where-Object { "$_" -match '^backup created: ' }) | Select-Object -First 1
if (-not $backupLine) { Fail "backup create printed no 'backup created: <path>' line" }
$backupFile = ("$backupLine" -replace '^backup created: ', '').Trim()
if (-not (Test-Path -LiteralPath $backupFile)) { Fail "the backup file it named is not on disk: $backupFile" }
$backupSize = (Get-Item -LiteralPath $backupFile).Length
Ok "an encrypted backup exists ($backupFile, $backupSize bytes)"

# ---------------------------------------------------------------- 4. restore over the same device
Say "=== 4. backup restore (staging -> verify -> promote) ==="
# The restore replaces the live cluster, so the server this script started is stopped first; the
# command brings the promoted cluster up itself.
$stopped = Invoke-NativeDetaching $pgCtl @('-D', $PgData, '-m', 'fast', '-w', 'stop')
if ($stopped.ExitCode -ne 0) { Say "  (pg_ctl stop exited $($stopped.ExitCode) - continuing; the restore stops it itself)" }
$restore = Invoke-NativeDetaching $ApiExe @('backup', 'restore', '--file', $backupFile, '--pgdata', $PgData,
    '--live-port', "$PgPort", '--staging-port', "$StagingPort")
if ($restore.ExitCode -ne 0) { Fail "backup restore exited $($restore.ExitCode)" }
Ok "the restore promoted and verified"

# ---------------------------------------------------------------- 5. the data came back
Say "=== 5. the restored data is the data that was written ==="
$status2 = Invoke-Native $pgCtl @('-D', $PgData, 'status')
if ($status2.ExitCode -ne 0) {
    $restarted = Invoke-NativeDetaching $pgCtl @('-D', $PgData, '-w', '-t', '60', 'start', '-l', $PgLog)
    if ($restarted.ExitCode -ne 0) { Fail "the promoted cluster did not start (log: $PgLog)" }
}
$ready2 = Invoke-Native (Join-Path $PgBin 'pg_isready.exe') @('-h', '127.0.0.1', '-p', "$PgPort", '-t', '10')
$ready2.Output | ForEach-Object { Write-Host "  $_" }
if ($ready2.ExitCode -ne 0) { Fail "the promoted cluster does not answer pg_isready" }

$afterRun = Invoke-Native $ApiExe @('migrate', '--preflight-only')
if ($afterRun.ExitCode -ne 0) { Fail "migrate --preflight-only exited $($afterRun.ExitCode) after the restore" }
$after = ($afterRun.Output -join "`n") | ConvertFrom-Json
$appliedAfter = [int]$after.applied_count
if ($appliedAfter -ne $appliedBefore) {
    Fail "the restored schema is not the schema that was backed up (before=$appliedBefore, after=$appliedAfter)"
}
Ok "the schema came back (applied=$appliedAfter, was $appliedBefore)"

# The branch is the marker: it was written by the product before the backup, and the product is the
# thing that says whether it is still there. bootstrap-branch refuses a second first-branch, which is
# the signal that the row survived; a device that lost its data would create it happily.
$branchAgain = Invoke-Native $ApiExe @('bootstrap-branch', '--name', 'Backup-Drill')
$branchAgain.Output | ForEach-Object { Write-Host "  $_" }
if ($branchAgain.ExitCode -eq 0) {
    Fail "the branch written before the backup is gone: the product created it again after the restore"
}
Ok "the branch written before the backup is still there (a second bootstrap refused, exit $($branchAgain.ExitCode))"

Say ""
Say "RESULT: backup create, restore and the data-survival check all passed on this machine."
Say "NOT PROVED HERE: the API routes a pharmacist clicks (POST /api/v1/system/backup/create and"
Say "/restore). Both answer 403 on a device with no licence, so this script drives the CLI instead."
exit 0
