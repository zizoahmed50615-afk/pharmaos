<#
.SYNOPSIS
The migration gates, on a scratch cluster, on the machine that has to run them.

.DESCRIPTION
These three gates used to run in ci.yml on ubuntu-latest with a postgres:17 service
container. That job has never executed a single step on this account - the hosted
runners are not available to it - so the gates have been red for weeks without ever
having been run. This script runs the same three gates, in the same order, against a
scratch PostgreSQL 17 cluster it creates and destroys, on the self-hosted runner:

  1. RBAC seed freshness: regenerate the seed from packages/shared/permissions.ts and
     fail if the committed seeds differ.
  2. up / down / re-up: every migration has a paired down, downs run in reverse order,
     the schema returns to baseline, and the ups apply again on top.
  3. Idempotent double apply: the second apply must only skip.

It never touches the installed product's cluster (5433/55433) or %ProgramData%: the
scratch cluster lives under %TEMP% and is deleted at the end, and the port is picked
free rather than fixed.
#>
param(
    [string]$PgBin = "",
    [switch]$Keep
)

$ErrorActionPreference = 'Stop'
$RepoRoot = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'ps-native.ps1')
. (Join-Path $PSScriptRoot 'pg-toolchain.ps1')

$failures = 0
function Step([string]$Name) { Write-Host "`n=== $Name ===" -ForegroundColor Cyan }
function Pass([string]$What) { Write-Host "  PASS  $What" -ForegroundColor Green }
function Fail([string]$What) { Write-Host "  FAIL  $What" -ForegroundColor Red; $script:failures++ }

# ------------------------------------------------------------------ toolchain
Step 'toolchain'
if (-not $PgBin) {
    $PgBin = Resolve-PgBin -Candidates @(
        (Join-Path $env:ProgramFiles 'PharmaOS\resources\pg\bin'),
        (Join-Path $env:ProgramFiles 'PostgreSQL\17\bin'),
        (Join-Path $env:USERPROFILE 'scoop\apps\postgresql\current\bin')
    ) -RequiredMajor 17
}
if (-not $PgBin -or -not (Test-Path $PgBin)) { throw "no PostgreSQL 17 bin directory (pass -PgBin)" }
$exe = if ($IsWindows) { '.exe' } else { '' }
$InitDb = Join-Path $PgBin "initdb$exe"
$PgCtl = Join-Path $PgBin "pg_ctl$exe"
$Createdb = Join-Path $PgBin "createdb$exe"
$version = (& (Join-Path $PgBin "postgres$exe") --version) -join ' '
Write-Host "  postgres: $version ($PgBin)"
if ($version -notmatch '\b17\.') { throw "PostgreSQL 17 is required (found: $version)" }

# The bash gates call psql from PATH, so the product's own 17 client goes first.
# The separator is the platform's: ';' on Windows, ':' on POSIX. Hardcoding ';'
# put the whole string into PATH as one entry on Linux, so the product's psql was never
# found and the gate would have failed on a runner it can otherwise run on.
$env:PATH = "$PgBin$([IO.Path]::PathSeparator)$env:PATH"
# Git Bash, not the WSL stub. `Get-Command bash` on Windows resolves to
# C:\Windows\System32\bash.exe, which is the WSL launcher: on a machine with no WSL
# distribution it fails with "execvpe(/bin/bash) failed: No such file or directory",
# which is exactly how the first run of this gate failed (checks job, run 49409730789).
$candidates = @()
$gitCmd = Get-Command git -ErrorAction SilentlyContinue
if ($gitCmd) {
    $gitRoot = Split-Path -Parent (Split-Path -Parent $gitCmd.Source)
    $candidates += (Join-Path $gitRoot 'bin\bash.exe')
    $candidates += (Join-Path $gitRoot 'usr\bin\bash.exe')
}
$candidates += @("$env:ProgramFiles\Git\bin\bash.exe", 'D:\Program Files\Git\bin\bash.exe')
$bash = $null
foreach ($candidate in $candidates) {
    if (-not (Test-Path $candidate)) { continue }
    $probe = (& $candidate --version 2>&1) -join ' '
    # The string path, not the FileInfo: FileInfo has FullName, not Source, and
    # `& $fileInfo.Source` is what failed twice on the runner (checks job, runs
    # 49416808873 and 49419862977).
    if ($probe -match 'GNU bash') { $bash = $candidate; break }
}
if (-not $bash -and -not $IsWindows) {
    # POSIX: there is no WSL stub to dodge, so PATH's bash is the right answer and the
    # script stays usable in a Linux development loop.
    $onPath = Get-Command bash -ErrorAction SilentlyContinue
    if ($onPath) {
        $probe = (& $onPath.Source --version 2>&1) -join ' '
        if ($probe -match 'GNU bash') { $bash = $onPath.Source }
    }
}
if (-not $bash) { throw 'Git Bash is not available; the migration gates are bash scripts (the WSL bash.exe is not one of them)' }
$bashVersion = ((& $bash --version) -join ' ').Split([Environment]::NewLine)[0]
Write-Host "  bash: $bash ($bashVersion)"
$node = Get-Command node -ErrorAction SilentlyContinue
if (-not $node) { throw 'node is not on PATH; the RBAC seed gate needs it' }
Write-Host "  node: $((& $node.Source --version) -join ' ')"

# ------------------------------------------------------- scratch cluster
Step 'scratch cluster'
$port = 0
$listener = New-Object System.Net.Sockets.TcpListener([System.Net.IPAddress]::Loopback, 0)
$listener.Start()
$port = ([System.Net.IPEndPoint]$listener.LocalEndpoint).Port
$listener.Stop()
$scratch = Join-Path ([System.IO.Path]::GetTempPath()) ("pharmaos-migrations-" + [guid]::NewGuid().ToString('N').Substring(0, 8))
Write-Host "  scratch cluster: $scratch on 127.0.0.1:$port (deleted at the end)"
$started = $false
try {
    $init = Invoke-Native -FilePath $InitDb -Label 'initdb' -TimeoutSeconds 300 -Arguments @(
        '-D', $scratch, '-U', 'postgres', '-A', 'trust', '-E', 'UTF8',
        # The installer's contract (backup_service._init_staging), so a migration
        # that works here works on the database a pharmacy runs.
        '--locale-provider=icu', '--icu-locale=ar-EG'
    )
    if ($init.Code -ne 0) { throw "initdb failed; its own error is in the log above" }
    # THE SOCKET GOES IN THE SCRATCH DIRECTORY, NOT /var/run/postgresql. Debian's and
    # Ubuntu's PostgreSQL is built with that directory as the compiled-in default, and on
    # a hosted runner it belongs to the postgres user: the cluster starts, cannot create
    # its lock file, and pg_ctl -w fails with a message that names only server.log. On
    # Windows there are no unix sockets and the setting is ignored, which is why the
    # self-hosted runner never needed it.
    $socketDir = if ($IsWindows) { '' } else { " -c unix_socket_directories=$scratch" }
    $up = Invoke-Native -FilePath $PgCtl -Label 'pg_ctl start' -TimeoutSeconds 120 -Arguments @(
        '-D', $scratch, '-l', (Join-Path $scratch 'server.log'),
        '-o', "-p $port -c listen_addresses=127.0.0.1$socketDir", '-w', 'start'
    )
    if ($up.Code -ne 0) {
        # THE REASON IS THE SERVER'S OWN WORDS. The refusal above names a log file nobody
        # can read from a hosted run; the last lines of it are what the annotation shows.
        $log = Join-Path $scratch 'server.log'
        if (Test-Path $log) {
            Write-Host '  --- server.log (last 20 lines) ---'
            Get-Content -LiteralPath $log -Tail 20 | ForEach-Object { Write-Host "  $_" }
        }
        throw "the scratch cluster did not start; its own log is printed above and in $log"
    }
    $started = $true
    $db = Invoke-Native -FilePath $Createdb -Label 'createdb' -TimeoutSeconds 60 -Arguments @(
        '-h', '127.0.0.1', '-p', "$port", '-U', 'postgres', 'pharmaos_updown'
    )
    if ($db.Code -ne 0) { throw 'could not create pharmaos_updown in the scratch cluster' }
    $env:DATABASE_URL = "postgresql://postgres@127.0.0.1:$port/pharmaos_updown"
    Write-Host "  database pharmaos_updown created"

    # ------------------------------------------------------- gate 1
    Step 'gate 1: RBAC seed freshness (no drift from permissions.ts)'
    $seed = Invoke-Native -FilePath $node.Source -Label 'generate-rbac-seed' -TimeoutSeconds 120 -Arguments @(
        '--experimental-strip-types', (Join-Path $RepoRoot 'packages\db\scripts\generate-rbac-seed.ts')
    )
    if ($seed.Code -ne 0) {
        Fail 'the seed generator itself failed (its output is above)'
    }
    else {
        $diff = Invoke-Native -FilePath 'git' -Label 'git diff' -TimeoutSeconds 60 -WorkingDirectory $RepoRoot -Arguments @(
            'diff', '--exit-code', '--', 'packages/db/seeds/'
        )
        if ($diff.Code -eq 0) { Pass 'the committed seeds match permissions.ts' }
        else { Fail "packages/db/seeds/ drifted from permissions.ts (regenerate and commit):`n$($diff.Output)" }
    }

    # ------------------------------------------------------- gate 2
    Step 'gate 2: up / down / re-up (every migration has a paired down)'
    $updown = Invoke-Native -FilePath $bash -Label 'verify-up-down.sh' -TimeoutSeconds 900 -Arguments @(
        (Join-Path $RepoRoot 'packages/db/scripts/verify-up-down.sh')
    )
    if ($updown.Code -eq 0) { Pass 'up / down / clean / re-up' }
    else { Fail "verify-up-down.sh exited $($updown.Code) (its output is above)" }

    # ------------------------------------------------------- gate 3
    Step 'gate 3: idempotent double apply (the second run only skips)'
    $first = Invoke-Native -FilePath $bash -Label 'apply #1' -TimeoutSeconds 900 -Arguments @(
        (Join-Path $RepoRoot 'packages/db/scripts/apply-migrations.sh')
    )
    if ($first.Code -ne 0) {
        Fail "the first apply exited $($first.Code) (its output is above)"
    }
    else {
        $second = Invoke-Native -FilePath $bash -Label 'apply #2' -TimeoutSeconds 900 -Arguments @(
            (Join-Path $RepoRoot 'packages/db/scripts/apply-migrations.sh')
        )
        if ($second.Code -ne 0) { Fail "the second apply exited $($second.Code)" }
        elseif ($second.Output -match '(?m)^apply\b') { Fail "the second apply re-applied migrations instead of skipping:`n$($second.Output)" }
        else { Pass 'the second apply skipped everything' }
    }
}
finally {
    if ($started -and -not $Keep) {
        $stop = Invoke-Native -FilePath $PgCtl -Label 'pg_ctl stop' -TimeoutSeconds 120 -Arguments @(
            '-D', $scratch, '-m', 'fast', '-w', 'stop'
        )
        Write-Host "  cluster stopped (pg_ctl exit $($stop.Code))"
    }
    if (-not $Keep -and (Test-Path $scratch)) { Remove-Item -Recurse -Force $scratch -ErrorAction SilentlyContinue }
    if (-not $Keep) { Write-Host '  scratch cluster deleted' }
}

if ($failures -gt 0) {
    Write-Host "`nmigrations: $failures gate(s) failed" -ForegroundColor Red
    exit 1
}
Write-Host "`nmigrations: every gate passed" -ForegroundColor Green
