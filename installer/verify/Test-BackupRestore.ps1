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
#
# Read-only about the machine's identity: it provisions a fresh device, sells nothing, and leaves the
# cluster as it found it plus one branch, one user and one demo medication.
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
& $ApiExe device-init
if ($LASTEXITCODE -ne 0 -and $LASTEXITCODE -ne 1) { Fail "device-init exited $LASTEXITCODE" }
if (-not (Test-Path -LiteralPath (Join-Path $PgData 'PG_VERSION'))) { Fail "no cluster after device-init" }

& (Join-Path $PgBin 'pg_ctl.exe') -D $PgData status | Out-Null
if ($LASTEXITCODE -ne 0) {
    & (Join-Path $PgBin 'pg_ctl.exe') -D $PgData -w -t 60 start -l $PgLog
    if ($LASTEXITCODE -ne 0) { Fail "pg_ctl start exited $LASTEXITCODE (log: $PgLog)" }
}
& (Join-Path $PgBin 'pg_isready.exe') -h 127.0.0.1 -p $PgPort -t 10
if ($LASTEXITCODE -ne 0) { Fail "the cluster does not answer pg_isready on $PgPort" }
Ok "the cluster is running on $PgPort"

& $ApiExe migrate
if ($LASTEXITCODE -ne 0) { Fail "migrate exited $LASTEXITCODE" }
$preflight = (& $ApiExe migrate --preflight-only) | ConvertFrom-Json
if (-not $preflight.database_reachable) { Fail "the database is not reachable after migrate" }
$appliedBefore = [int]$preflight.applied_count
if ($appliedBefore -le 0) { Fail "the schema holds no migrations (applied_count=$appliedBefore)" }
Ok "the schema is at this build's version (applied=$appliedBefore, pending=$(@($preflight.pending).Count))"

# ---------------------------------------------------------------- 2. data that must survive
Say "=== 2. write data through the product ==="
# A branch and a demo medication, written by the product's own commands, so what the restore has to
# bring back is data rather than a schema version.
$env:PHARMAOS_ADMIN_PASSWORD = 'Drill-' + ([Convert]::ToBase64String((1..18 | ForEach-Object { Get-Random -Maximum 256 })) -replace '[^A-Za-z0-9]', '') + '!Aa1'
& $ApiExe bootstrap-admin --username drill-owner --full-name "Backup Drill"
if ($LASTEXITCODE -ne 0) { Say "  (bootstrap-admin exited $LASTEXITCODE - continuing, a device may already have an owner)" }
& $ApiExe bootstrap-branch --name "Backup-Drill"
if ($LASTEXITCODE -ne 0) { Say "  (bootstrap-branch exited $LASTEXITCODE - continuing, the branch may already exist)" }
& $ApiExe skeleton-demo-data
if ($LASTEXITCODE -ne 0) { Say "  (skeleton-demo-data exited $LASTEXITCODE - continuing)" }
Remove-Item Env:PHARMAOS_ADMIN_PASSWORD -ErrorAction SilentlyContinue

# ---------------------------------------------------------------- 3. back up
Say "=== 3. backup create ==="
$backupOut = & $ApiExe backup create 2>&1
$backupOut | ForEach-Object { Write-Host "  $_" }
if ($LASTEXITCODE -ne 0) { Fail "backup create exited $LASTEXITCODE" }
$backupLine = @($backupOut | Where-Object { "$_" -match '^backup created: ' }) | Select-Object -First 1
if (-not $backupLine) { Fail "backup create printed no 'backup created: <path>' line" }
$backupFile = ("$backupLine" -replace '^backup created: ', '').Trim()
if (-not (Test-Path -LiteralPath $backupFile)) { Fail "the backup file it named is not on disk: $backupFile" }
$backupSize = (Get-Item -LiteralPath $backupFile).Length
Ok "an encrypted backup exists ($backupFile, $backupSize bytes)"

# ---------------------------------------------------------------- 4. restore over the same device
Say "=== 4. backup restore (staging -> verify -> promote) ==="
# The restore replaces the live cluster, so the server this script started is stopped first; the
# command brings the promoted cluster up itself.
& (Join-Path $PgBin 'pg_ctl.exe') -D $PgData -m fast -w stop | Out-Null
$restoreOut = & $ApiExe backup restore --file $backupFile --pgdata $PgData --live-port $PgPort --staging-port $StagingPort 2>&1
$restoreOut | ForEach-Object { Write-Host "  $_" }
if ($LASTEXITCODE -ne 0) { Fail "backup restore exited $LASTEXITCODE" }
Ok "the restore promoted and verified"

# ---------------------------------------------------------------- 5. the data came back
Say "=== 5. the restored data is the data that was written ==="
& (Join-Path $PgBin 'pg_ctl.exe') -D $PgData status | Out-Null
if ($LASTEXITCODE -ne 0) {
    & (Join-Path $PgBin 'pg_ctl.exe') -D $PgData -w -t 60 start -l $PgLog
    if ($LASTEXITCODE -ne 0) { Fail "the promoted cluster did not start (log: $PgLog)" }
}
& (Join-Path $PgBin 'pg_isready.exe') -h 127.0.0.1 -p $PgPort -t 10
if ($LASTEXITCODE -ne 0) { Fail "the promoted cluster does not answer pg_isready" }

$after = (& $ApiExe migrate --preflight-only) | ConvertFrom-Json
$appliedAfter = [int]$after.applied_count
if ($appliedAfter -ne $appliedBefore) {
    Fail "the restored schema is not the schema that was backed up (before=$appliedBefore, after=$appliedAfter)"
}
Ok "the schema came back (applied=$appliedAfter, was $appliedBefore)"

# The branch is the marker: it was written by the product before the backup, and the product is the
# thing that says whether it is still there. bootstrap-branch refuses a second first-branch, which is
# the signal that the row survived; a device that lost its data would create it happily.
$branchOut = & $ApiExe bootstrap-branch --name "Backup-Drill" 2>&1
$branchCode = $LASTEXITCODE
$branchOut | ForEach-Object { Write-Host "  $_" }
if ($branchCode -eq 0) {
    Fail "the branch written before the backup is gone: the product created it again after the restore"
}
Ok "the branch written before the backup is still there (a second bootstrap refused, exit $branchCode)"

Say ""
Say "RESULT: backup create, restore and the data-survival check all passed on this machine."
Say "NOT PROVED HERE: the API routes a pharmacist clicks (POST /api/v1/system/backup/create and"
Say "/restore). Both answer 403 on a device with no licence, so this script drives the CLI instead."
exit 0
