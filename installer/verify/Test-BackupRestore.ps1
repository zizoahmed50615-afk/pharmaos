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
# NO PIPES, NO REDIRECTION, ANYWHERE. Three hosted runs paid for this. A pipe (`$out = & $exe ... 2>&1`)
# is a handle a surviving child holds open, and the parent then waits on end-of-stream for ever:
# `pg_ctl start` detaches a postmaster that inherits it, and `device-init` spawns children of its own.
# install-steps.ps1:96-99 says it, launch-rehearsal.ps1 implements it with Start-Process and file
# redirection, and installer/README.md now carries the rule where a person writing a new script meets
# it. This drill takes the simplest form of it: every command writes straight to the job log, the exit
# code comes from $LASTEXITCODE, and anything the script needs to know about the RESULT is read from
# the filesystem rather than parsed out of a stream.
# The exit code comes back through a script-scoped variable rather than as a return value, because a
# return value would mean the caller CAPTURES the function's output - and capturing output is the pipe
# this file exists not to use. Called without assignment, the command's output goes straight to the
# job log, where an operator reads it anyway.
$script:LastCode = 0
function Invoke-Checked {
    param([string]$Exe, [string[]]$Arguments = @())
    $ErrorActionPreference = 'Continue'
    & $Exe @Arguments
    $script:LastCode = $LASTEXITCODE
}

$Root = if ($InstallRoot) { $InstallRoot } else { Join-Path $env:ProgramFiles 'PharmaOS' }
$ApiExe = Join-Path $Root 'resources\api\pharmaos-api.exe'
$PgBin = Join-Path $Root 'resources\pg\bin'
if (-not (Test-Path $ApiExe)) { Fail "no installed API at $ApiExe - install the artifact first" }
if (-not (Test-Path (Join-Path $PgBin 'initdb.exe'))) { Fail "no bundled PostgreSQL at $PgBin" }

$DataDir = Join-Path $env:ProgramData 'PharmaOS'
$PgData = Join-Path $DataDir 'pgdata'
$PgLog = Join-Path $DataDir 'logs\pg.log'
$null = New-Item -ItemType Directory -Force -Path (Join-Path $DataDir 'logs')

# The device's own environment: production paths, the bundled server, and the ports this script uses.
$env:PHARMAOS_ENV = 'production'
$env:PG_BIN_DIR = $PgBin
$env:DB_PORT = "$PgPort"
$env:PATH = "$env:SystemRoot\System32;$env:SystemRoot;$PgBin"

Get-Process pharmaos-api -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue

# ---------------------------------------------------------------- 1. a device with a schema
Say "=== 1. provision, start, migrate ==="
Invoke-Checked $ApiExe @('device-init')
$deviceInit = $script:LastCode
if ($deviceInit -ne 0 -and $deviceInit -ne 1) { Fail "device-init exited $deviceInit" }
if (-not (Test-Path -LiteralPath (Join-Path $PgData 'PG_VERSION'))) { Fail "no cluster after device-init" }

$pgCtl = Join-Path $PgBin 'pg_ctl.exe'
Invoke-Checked $pgCtl @('-D', $PgData, 'status')
$status = $script:LastCode
if ($status -ne 0) {
    $started = Invoke-Checked $pgCtl @('-D', $PgData, '-w', '-t', '60', 'start', '-l', $PgLog)
    if ($started -ne 0) { Fail "pg_ctl start exited $started (log: $PgLog)" }
}
Invoke-Checked (Join-Path $PgBin 'pg_isready.exe') @('-h', '127.0.0.1', '-p', "$PgPort", '-t', '10')
$ready = $script:LastCode
if ($ready -ne 0) { Fail "the cluster does not answer pg_isready on $PgPort" }
Ok "the cluster is running on $PgPort"

Invoke-Checked $ApiExe @('migrate')
$migrate = $script:LastCode
if ($migrate -ne 0) { Fail "migrate exited $migrate" }
# The preflight's JSON is the one output the script must read, and it is written to a FILE so that
# reading it needs no pipe: the CLI prints to stdout, so it is captured by the caller's own redirect.
$preflightJson = Join-Path $DataDir 'logs\drill-preflight.json'
& $ApiExe migrate --preflight-only > $preflightJson
if ($LASTEXITCODE -ne 0) { Fail "migrate --preflight-only exited $LASTEXITCODE" }
$preflight = Get-Content -LiteralPath $preflightJson -Raw | ConvertFrom-Json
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
Invoke-Checked $ApiExe @('bootstrap-admin', '--username', 'drill-owner', '--full-name', 'Backup Drill')
$admin = $script:LastCode
if ($admin -ne 0) { Say "  (bootstrap-admin exited $admin - a device may already have an owner)" }
Invoke-Checked $ApiExe @('bootstrap-branch', '--name', 'Backup-Drill')
$branch = $script:LastCode
if ($branch -ne 0) { Say "  (bootstrap-branch exited $branch - the branch may already exist)" }
Invoke-Checked $ApiExe @('skeleton-demo-data')
$demo = $script:LastCode
if ($demo -ne 0) { Say "  (skeleton-demo-data exited $demo)" }
Remove-Item Env:PHARMAOS_ADMIN_PASSWORD -ErrorAction SilentlyContinue

# ---------------------------------------------------------------- 3. back up
Say "=== 3. backup create ==="
# The backup directory is empty before this call, so the file it produced is the one that appeared -
# read from the filesystem, not parsed out of a stream.
$backupDir = Join-Path $DataDir 'backups'
$before = @(Get-ChildItem -LiteralPath $backupDir -Filter '*.pharmaos-backup' -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName })
Invoke-Checked $ApiExe @('backup', 'create')
$backup = $script:LastCode
if ($backup -ne 0) { Fail "backup create exited $backup; the CLI's own reason is above (it prints 'backup failed: <reason>' to stderr)" }
$after = @(Get-ChildItem -LiteralPath $backupDir -Filter '*.pharmaos-backup' -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName })
$new = @($after | Where-Object { $before -notcontains $_ })
if ($new.Count -eq 0) { Fail "backup create exited 0 but no new *.pharmaos-backup file appeared in $backupDir" }
$backupFile = @($new | Sort-Object { (Get-Item -LiteralPath $_).LastWriteTime } -Descending)[0]
if (-not (Test-Path -LiteralPath $backupFile)) { Fail "the backup file is not on disk: $backupFile" }
$backupSize = (Get-Item -LiteralPath $backupFile).Length
Ok "an encrypted backup exists ($backupFile, $backupSize bytes)"

# ---------------------------------------------------------------- 4. restore over the same device
Say "=== 4. backup restore (staging -> verify -> promote) ==="
# The restore replaces the live cluster, so the server this script started is stopped first; the
# command brings the promoted cluster up itself.
Invoke-Checked $pgCtl @('-D', $PgData, '-m', 'fast', '-w', 'stop')
$stopped = $script:LastCode
if ($stopped -ne 0) { Say "  (pg_ctl stop exited $stopped - continuing; the restore stops it itself)" }
Invoke-Checked $ApiExe @('backup', 'restore', '--file', $backupFile, '--pgdata', $PgData,
    '--live-port', "$PgPort", '--staging-port', "$StagingPort")
$restore = $script:LastCode
if ($restore -ne 0) { Fail "backup restore exited $restore" }
Ok "the restore promoted and verified"

# ---------------------------------------------------------------- 5. the data came back
Say "=== 5. the restored data is the data that was written ==="
Invoke-Checked $pgCtl @('-D', $PgData, 'status')
$status2 = $script:LastCode
if ($status2 -ne 0) {
    $restarted = Invoke-Checked $pgCtl @('-D', $PgData, '-w', '-t', '60', 'start', '-l', $PgLog)
    if ($restarted -ne 0) { Fail "the promoted cluster did not start (log: $PgLog)" }
}
Invoke-Checked (Join-Path $PgBin 'pg_isready.exe') @('-h', '127.0.0.1', '-p', "$PgPort", '-t', '10')
$ready2 = $script:LastCode
if ($ready2 -ne 0) { Fail "the promoted cluster does not answer pg_isready" }

$afterJson = Join-Path $DataDir 'logs\drill-preflight-after.json'
& $ApiExe migrate --preflight-only > $afterJson
if ($LASTEXITCODE -ne 0) { Fail "migrate --preflight-only exited $LASTEXITCODE after the restore" }
$after = Get-Content -LiteralPath $afterJson -Raw | ConvertFrom-Json
$appliedAfter = [int]$after.applied_count
if ($appliedAfter -ne $appliedBefore) {
    Fail "the restored schema is not the schema that was backed up (before=$appliedBefore, after=$appliedAfter)"
}
Ok "the schema came back (applied=$appliedAfter, was $appliedBefore)"

# The branch is the marker: it was written by the product before the backup, and the product is the
# thing that says whether it is still there. bootstrap-branch refuses a second first-branch, which is
# the signal that the row survived; a device that lost its data would create it happily.
Invoke-Checked $ApiExe @('bootstrap-branch', '--name', 'Backup-Drill')
$branchAgain = $script:LastCode
if ($branchAgain -eq 0) {
    Fail "the branch written before the backup is gone: the product created it again after the restore"
}
Ok "the branch written before the backup is still there (a second bootstrap refused, exit $branchAgain)"

Say ""
Say "RESULT: backup create, restore and the data-survival check all passed on this machine."
Say "NOT PROVED HERE: the API routes a pharmacist clicks (POST /api/v1/system/backup/create and"
Say "/restore). Both answer 403 on a device with no licence, so this script drives the CLI instead."
exit 0
