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
    [int]$ApiPort = 8000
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
# EVERY COMMAND GOES THROUGH Start-Process WITH ITS OUTPUT TO FILES, AND THE REASON IS RUN 52720413766.
# That run had no pipe, no 2>&1 and no captured output anywhere in this file, and it still hung for
# fifteen minutes - on `pg_ctl start`, which is where the postmaster is born. The line was
# `& $pgCtl @('-D', $PgData, '-w', '-t', '60', 'start', '-l', $PgLog)` INSIDE A FUNCTION.
#
# The lesson the earlier three runs did not teach: `& $exe` is not the same thing at script scope and
# inside a function. At script scope PowerShell hands the child the console; inside a function it gives
# it a PIPE, because the function's output has to be collectable. pg_ctl exits, the postmaster it
# started inherits the write end of that pipe, and PowerShell's read never sees EOF - so the call
# returns only when the database stops, which is never. Run 52701657885 got past this exact line only
# because it was at script scope there.
#
# Start-Process with -RedirectStandardOutput/-RedirectStandardError hands the child FILES. No pipe
# exists to be held open, so nothing a child does can block the call. The files are printed to the job
# log after the process exits, which is why the log still reads like a transcript.
$script:LastCode = 0
$script:LastOut = ''
$script:LastErr = ''
function Invoke-Logged {
    # One command, its output to FILES, its exit code to a FILE, and a bounded wait.
    #
    # The exit code does not come from the Process object. Run 52737506268 printed "its exit code was
    # not readable" for every single command on a hosted Windows runner - Start-Process -PassThru
    # returned an object whose ExitCode was $null even after the parameterless WaitForExit() - so the
    # gates that read codes were reading nothing. A one-line .cmd wrapper writes %ERRORLEVEL% to a file
    # after the command runs, which is a fact on disk rather than a property of a process object, and
    # it is read back like every other fact in this script.
    #
    # The wrapper also keeps the two properties that four earlier runs paid for: the child gets FILES
    # for stdout and stderr (never a pipe a survivor could hold open), and nothing waits for anything
    # but cmd, which waits only for the command it was given - not for the postmaster that command
    # started.
    param([string]$Exe, [string[]]$Arguments = @(), [string]$Tag = 'cmd', [int]$TimeoutSeconds = 300)
    $out = Join-Path $DataDir ("logs\drill-" + $Tag + ".out.log")
    $err = Join-Path $DataDir ("logs\drill-" + $Tag + ".err.log")
    $codeFile = Join-Path $DataDir ("logs\drill-" + $Tag + ".code.txt")
    $cmdFile = Join-Path $DataDir ("logs\drill-" + $Tag + ".cmd")
    foreach ($file in @($out, $err, $codeFile, $cmdFile)) {
        Remove-Item -LiteralPath $file -Force -ErrorAction SilentlyContinue
    }
    $quoted = @($Arguments | ForEach-Object { if ($_ -match '[\s"]') { '"' + ($_ -replace '"', '""') + '"' } else { $_ } })
    $line = '@echo off' + "`r`n" +
        '"' + $Exe + '" ' + ($quoted -join ' ') + ' > "' + $out + '" 2> "' + $err + '"' + "`r`n" +
        # the space before > is load-bearing: `echo %ERRORLEVEL%> file` is parsed as `echo 0> file`,
        # which redirects stdin and leaves an empty file - a classic cmd trap that would have made
        # every exit code "unreadable" for a second, different reason.
        'echo %ERRORLEVEL% > "' + $codeFile + '"' + "`r`n"
    Set-Content -LiteralPath $cmdFile -Value $line -Encoding ASCII

    # Through the command processor, not the .cmd directly: CreateProcess cannot start a .cmd, and
    # -NoNewWindow forces CreateProcess. cmd waits for the one command it was given and nothing else.
    $proc = Start-Process -FilePath $env:ComSpec -ArgumentList @('/c', ('"' + $cmdFile + '"')) -NoNewWindow -PassThru
    $timedOut = $false
    try {
        if (-not $proc.WaitForExit($TimeoutSeconds * 1000)) { $timedOut = $true }
    }
    finally {
        if ($timedOut) { try { $proc.Kill() } catch { } }
    }
    # -Encoding UTF8, because the CLI now writes UTF-8 (it sets the console to code page 65001 and
    # reconfigures its streams) and Windows PowerShell's default file encoding would decode those
    # bytes as ANSI: run 52749308819's log shows the Arabic reminder as "ØªÙ†Ø¨ÙŠÙ‡" - the right
    # bytes read through the wrong decoder, which is this drill misreporting the child rather than the
    # child being wrong.
    foreach ($file in @($out, $err)) {
        if (Test-Path -LiteralPath $file) {
            Get-Content -LiteralPath $file -Encoding UTF8 | ForEach-Object { Say ('  | ' + $_) }
        }
    }
    $script:LastOut = $out
    $script:LastErr = $err
    if ($timedOut) {
        Fail ("$Tag did not exit within $TimeoutSeconds seconds; its output is in $out and $err")
    }
    $code = $null
    if (Test-Path -LiteralPath $codeFile) {
        $raw = (Get-Content -LiteralPath $codeFile -Raw).Trim()
        $parsed = 0
        if ([int]::TryParse($raw, [ref]$parsed)) { $code = $parsed }
    }
    if ($null -eq $code) {
        Say ('  (note: ' + $Tag + ' finished but wrote no exit code; the checks that follow decide on the result)')
        $script:LastCode = $null
    }
    else {
        $script:LastCode = $code
    }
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
Invoke-Logged -Exe $ApiExe -Arguments @('device-init') -Tag 'device-init'
$deviceInit = $script:LastCode
if ($null -ne $deviceInit -and $deviceInit -ne 0 -and $deviceInit -ne 1) { Fail "device-init exited $deviceInit" }
if (-not (Test-Path -LiteralPath (Join-Path $PgData 'PG_VERSION'))) { Fail "no cluster after device-init" }

$pgCtl = Join-Path $PgBin 'pg_ctl.exe'
Invoke-Logged -Exe $pgCtl -Arguments @('-D', $PgData, 'status') -Tag 'pg-status'
$status = $script:LastCode
if ($null -eq $status -or $status -ne 0) {
    Invoke-Logged -Exe $pgCtl -Arguments @('-D', $PgData, '-w', '-t', '60', 'start', '-l', $PgLog) -Tag 'pg-start'
    $started = $script:LastCode
    if ($null -ne $started -and $started -ne 0) { Fail "pg_ctl start exited $started (log: $PgLog)" }
}
Invoke-Logged -Exe (Join-Path $PgBin 'pg_isready.exe') -Arguments @('-h', '127.0.0.1', '-p', "$PgPort", '-t', '10') -Tag 'pg-isready'
$ready = $script:LastCode
# pg_isready prints the answer itself - "<host>:<port> - accepting connections" - so its own words
# decide, and a missing exit code does not turn a ready cluster into an unready one.
$readySaid = if (Test-Path -LiteralPath $script:LastOut) { (Get-Content -LiteralPath $script:LastOut -Raw) } else { '' }
if (-not ($readySaid -match 'accepting connections')) {
    if ($null -eq $ready -or $ready -ne 0) { Fail "the cluster does not answer pg_isready on $PgPort" }
}
Ok "the cluster is running on $PgPort"

Invoke-Logged -Exe $ApiExe -Arguments @('migrate') -Tag 'migrate' -TimeoutSeconds 600
$migrate = $script:LastCode
if ($null -ne $migrate -and $migrate -ne 0) { Fail "migrate exited $migrate" }
# The preflight's JSON is the one output the script must read, and it is a FILE: Start-Process wrote
# the command's stdout there, so reading it needs neither a pipe nor a captured return value.
Invoke-Logged -Exe $ApiExe -Arguments @('migrate', '--preflight-only') -Tag 'preflight'
if ($script:LastCode -ne 0) { Fail "migrate --preflight-only exited $script:LastCode" }
$preflight = Get-Content -LiteralPath $script:LastOut -Raw | ConvertFrom-Json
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
Invoke-Logged -Exe $ApiExe -Arguments @('bootstrap-admin', '--username', 'drill-owner', '--full-name', 'Backup Drill') -Tag 'bootstrap-admin'
$admin = $script:LastCode
if ($admin -ne 0) { Say "  (bootstrap-admin exited $admin - a device may already have an owner)" }
Invoke-Logged -Exe $ApiExe -Arguments @('bootstrap-branch', '--name', 'Backup-Drill') -Tag 'bootstrap-branch'
$branch = $script:LastCode
if ($branch -ne 0) { Say "  (bootstrap-branch exited $branch - the branch may already exist)" }
Invoke-Logged -Exe $ApiExe -Arguments @('skeleton-demo-data') -Tag 'demo-data'
$demo = $script:LastCode
if ($demo -ne 0) { Say "  (skeleton-demo-data exited $demo)" }
Remove-Item Env:PHARMAOS_ADMIN_PASSWORD -ErrorAction SilentlyContinue

# ---------------------------------------------------------------- 3. back up
Say "=== 3. backup create ==="
# The backup directory is empty before this call, so the file it produced is the one that appeared -
# read from the filesystem, not parsed out of a stream.
$backupDir = Join-Path $DataDir 'backups'
$before = @(Get-ChildItem -LiteralPath $backupDir -Filter '*.pharmaos-backup' -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName })
Invoke-Logged -Exe $ApiExe -Arguments @('backup', 'create') -Tag 'backup-create' -TimeoutSeconds 600
$backup = $script:LastCode
if ($null -ne $backup -and $backup -ne 0) { Fail "backup create exited $backup; the CLI's own reason is above (it prints 'backup failed: <reason>' to stderr)" }
$after = @(Get-ChildItem -LiteralPath $backupDir -Filter '*.pharmaos-backup' -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName })
$new = @($after | Where-Object { $before -notcontains $_ })
if ($new.Count -eq 0) { Fail "backup create exited 0 but no new *.pharmaos-backup file appeared in $backupDir" }
$backupFile = @($new | Sort-Object { (Get-Item -LiteralPath $_).LastWriteTime } -Descending)[0]
if (-not (Test-Path -LiteralPath $backupFile)) { Fail "the backup file is not on disk: $backupFile" }
$backupSize = (Get-Item -LiteralPath $backupFile).Length
Ok "an encrypted backup exists ($backupFile, $backupSize bytes)"

# ---------------------------------------------------------------- 4. restore over the same device
# THE RESTORE REFUSES TO RUN UNDER A RUNNING API, and it asks the device's own health endpoint to
# find out. The drill kills any API process at the start, but the installer can register a service
# that comes back, so the drill proves the API is NOT serving before it asks for a restore - and says
# what it found either way. Without this, a service that restarted would turn the drill into a test
# of the refusal instead of a test of the restore.
function Test-ApiServing {
    try {
        $probe = Invoke-WebRequest -Uri ("http://127.0.0.1:" + $ApiPort + "/api/v1/health") -TimeoutSec 2 -UseBasicParsing -ErrorAction Stop
        return ($probe.StatusCode -eq 200)
    }
    catch { return $false }
}
if (Test-ApiServing) {
    Say "  the API is answering on 127.0.0.1:$ApiPort - stopping it, because a restore must not run under a live server"
    Get-Process pharmaos-api -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 3
    if (Test-ApiServing) { Fail "the API is still answering on 127.0.0.1:$ApiPort after stopping it - the restore would be refused, correctly" }
    Say "  the API is down; the restore can proceed"
}
else {
    Say "  no API is answering on 127.0.0.1:$ApiPort, so nothing is serving from this cluster"
}
Say "=== 4. backup restore (staging -> verify -> promote) ==="
# The restore replaces the live cluster, so the server this script started is stopped first; the
# command brings the promoted cluster up itself.
Invoke-Logged -Exe $pgCtl -Arguments @('-D', $PgData, '-m', 'fast', '-w', 'stop') -Tag 'pg-stop'
$stopped = $script:LastCode
if ($stopped -ne 0) { Say "  (pg_ctl stop exited $stopped - continuing; the restore stops it itself)" }
# NO --staging-port. The route a pharmacist clicks does not pass one either: with no staging port the
# service asks the OS for a free loopback port and retries until it finds one. A drill that pinned
# 55433 was measuring a path the product does not have - and worse, 55433 sits inside Windows'
# ephemeral range, so the drill was the fragile thing and the product was fine.
Invoke-Logged -Exe $ApiExe -Arguments @('backup', 'restore', '--file', $backupFile, '--pgdata', $PgData,
    '--live-port', "$PgPort") -Tag 'restore'
$restore = $script:LastCode
if ($null -ne $restore -and $restore -ne 0) { Fail "backup restore exited $restore" }
# The port the restore took, read from its own log line rather than assumed: the service logs
# "restore staging cluster will listen on 127.0.0.1:<port>" before it builds anything.
# `-match`, not [regex]::Match: on Windows PowerShell 5.1 the .NET overload was handed a null input
# and threw ArgumentNullException after the restore had already succeeded (run 52758542486), which
# turned a passing restore into a failed step. The -match operator treats null as "no match".
$restoreErr = ''
if ($script:LastErr -and (Test-Path -LiteralPath $script:LastErr)) {
    $restoreErr = [string](Get-Content -LiteralPath $script:LastErr -Raw -Encoding UTF8)
}
$stagingPort = ''
if ($restoreErr -match 'restore staging cluster will listen on 127\.0\.0\.1:(\d+)') { $stagingPort = $Matches[1] }
if ($stagingPort) {
    Say ("  the restore took staging port " + $stagingPort + " from the OS, not a fixed one")
}
else {
    Say "  (the restore's log did not name its staging port - the report below is still the evidence)"
}
Ok "the restore promoted and verified"

# ---------------------------------------------------------------- 5. the data came back
Say "=== 5. the restored data is the data that was written ==="
Invoke-Logged -Exe $pgCtl -Arguments @('-D', $PgData, 'status') -Tag 'pg-status-after'
$status2 = $script:LastCode
if ($status2 -ne 0) {
    Invoke-Logged -Exe $pgCtl -Arguments @('-D', $PgData, '-w', '-t', '60', 'start', '-l', $PgLog) -Tag 'pg-start-after'
    $restarted = $script:LastCode
    if ($null -ne $restarted -and $restarted -ne 0) { Fail "the promoted cluster did not start (log: $PgLog)" }
}
Invoke-Logged -Exe (Join-Path $PgBin 'pg_isready.exe') -Arguments @('-h', '127.0.0.1', '-p', "$PgPort", '-t', '10') -Tag 'pg-isready-after'
$ready2 = $script:LastCode
$ready2Said = if (Test-Path -LiteralPath $script:LastOut) { (Get-Content -LiteralPath $script:LastOut -Raw) } else { '' }
if (-not ($ready2Said -match 'accepting connections')) {
    if ($null -eq $ready2 -or $ready2 -ne 0) { Fail "the promoted cluster does not answer pg_isready" }
}

Invoke-Logged -Exe $ApiExe -Arguments @('migrate', '--preflight-only') -Tag 'preflight-after'
if ($script:LastCode -ne 0) { Fail "migrate --preflight-only exited $script:LastCode after the restore" }
$after = Get-Content -LiteralPath $script:LastOut -Raw | ConvertFrom-Json
$appliedAfter = [int]$after.applied_count
if ($appliedAfter -ne $appliedBefore) {
    Fail "the restored schema is not the schema that was backed up (before=$appliedBefore, after=$appliedAfter)"
}
Ok "the schema came back (applied=$appliedAfter, was $appliedBefore)"

# The branch is the marker: it was written by the product before the backup, and the product is the
# thing that says whether it is still there. bootstrap-branch refuses a second first-branch, which is
# the signal that the row survived; a device that lost its data would create it happily.
Invoke-Logged -Exe $ApiExe -Arguments @('bootstrap-branch', '--name', 'Backup-Drill') -Tag 'bootstrap-branch-again'
$branchAgain = $script:LastCode
$gone = "the branch written before the backup is gone: the product created it again after the restore"
if ($null -eq $branchAgain) {
    # Unreadable code: the CLI refuses a second first-branch by printing to stderr
    # "branch already exists: <name> (<id>)" and returning 1 (cli.py:757-759), so the refusal itself
    # is the evidence that the row survived.
    $refused = (Test-Path -LiteralPath $script:LastErr) -and
        ((Get-Content -LiteralPath $script:LastErr -Raw) -match 'branch already exists')
    if (-not $refused) { Fail $gone }
}
elseif ($branchAgain -eq 0) {
    Fail $gone
}
Ok "the branch written before the backup is still there (a second bootstrap refused, exit $branchAgain)"

Say ""
Say "RESULT: backup create, restore and the data-survival check all passed on this machine."
Say "NOT PROVED HERE: the API routes a pharmacist clicks (POST /api/v1/system/backup/create and"
Say "/restore). Both answer 403 on a device with no licence, so this script drives the CLI instead."
exit 0
