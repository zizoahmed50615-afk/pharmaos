<#
.SYNOPSIS
Run the full PharmaOS test suite locally, against a throwaway PostgreSQL cluster.

.DESCRIPTION
This is the loop to run before a push. A regression caught here costs nothing; the
same regression caught by the Windows launch rehearsal costs fifty minutes of the
machine and the connection, and one defect per fifty minutes is how today went.

What it does, in order:
  1. Refuses to start unless the QA port is free and the scratch directory is under
     %TEMP%. Nothing here can reach a cluster it did not create.
  2. initdb a cluster in %TEMP%\pharmaos-qa-<random>, start it on 55444, create
     pharmaos_qa_test. The suite's own guard (apps/api/tests/conftest.py) refuses any
     host, port or database name that is not the isolated QA one, so both ends of
     this insist on the same thing.
  3. Assert, from inside the server, that the data directory is the scratch one.
  4. Apply the migrations and seeds (tools/apply-migrations.py, same semantics as the
     bash runner CI uses).
  5. ruff, black --check, mypy (skip with -SkipLint), then pytest for the API suite
     and the licence CLI suite.
  6. Stop the cluster and delete it, always, even on failure (-Keep to inspect it).

It never touches the installed product, its cluster on 55433, or %ProgramData%.
The installed product's cluster listens on 55433; this one is 55444 and lives in
%TEMP%, and both facts are checked rather than assumed.

.EXAMPLE
pwsh -NoProfile -File tools/test-local.ps1
  The full loop. The first run on a machine bootstraps a venv outside the checkout
(see tools/qa-env.ps1) and takes a couple of minutes; every run after it installs nothing
  longer; later runs are the suite alone.

.EXAMPLE
pwsh -NoProfile -File tools/test-local.ps1 -Only test_catalog_io
  One file while iterating. -Only passes -k to pytest; the scratch cluster and the
  migrations are the same, so it is the real thing, just narrower.

.EXAMPLE
pwsh -NoProfile -File tools/test-local.ps1 -SkipLint
  Suite only, when the linters have already run.
#>
param(
    # PostgreSQL 17 bin directory. Empty: scoop, then Program Files, then PATH.
    [string]$PgBin = "",
    # The suite's guard hard-codes 55444; this exists for the error message, not to
    # move it.
    [int]$Port = 55444,
    # Keep the scratch cluster and the venv behind for inspection.
    [switch]$Keep,
    # Recreate the virtualenv from scratch.
    [switch]$Refresh,
    # Allow the network, to fill the wheelhouse. Every other run is offline.
    [switch]$Prime,
    # Skip ruff / black / mypy.
    [switch]$SkipLint,
    # pytest -k expression, for one file or one test while iterating.
    [string]$Only = "",
    # Extra arguments for pytest, as a single string.
    [string]$PytestArgs = ""
)

$ErrorActionPreference = 'Stop'
# A CI SCRIPT MUST NEVER BE ABLE TO ASK A QUESTION. On 24 Dec 2026 (run 51539320533) the job was
# cancelled while pytest was running, and this script ended in the debugger:
#
#   At D:\a\pharmaos\pharmaos\tools\test-local.ps1:429 char:19
#   +         finally { Pop-Location }
#   Entering debug mode. Use h or ? for help.
#   [DBG]: PS D:\a\pharmaos\pharmaos\apps\api>>
#
# The cancel had already delivered its answer; what came back was a prompt, and the step waited
# for a human until the job's 180-minute cap expired. Nothing in this file sets a breakpoint or
# turns on tracing - the interrupt reached the finally in Run-Step and the host offered the
# debugger for it. So the host is told it may not ask: the workflow passes -NonInteractive to
# pwsh, and the two things that can stop a script to ask something are settled here.
$ConfirmPreference = 'None'
# And if something still ends the script, end it here with a code rather than unwinding to the
# host, which is what offered the prompt above.
trap {
    Write-Host "  ABORTED: $($_.Exception.GetType().Name): $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
$RepoRoot = Split-Path -Parent $PSScriptRoot
$ApiDir = Join-Path $RepoRoot 'apps\api'
# The catalogue build toolchain: Python in this repository, so it answers to the
# same ruff and black as the API.
$CatalogTools = Join-Path '..' (Join-Path '..' 'tools\catalog-egypt')
$Started = Get-Date
$Scratch = $null
$ClusterStarted = $false
# Every step's outcome, so the run can answer the four questions a reader asks of a
# suite: what ran, what passed, what failed, and what never ran. On the first Windows
# run (24 Dec) the answers had to be counted by hand off the step lines, because the
# script threw before it printed anything.
$script:steps = @()
# The reason the run stopped before the steps finished. A run that refuses early has no
# passes and no failures, and a summary of nothing reads as green.
$script:aborted = $null

function Phase([string]$Name) {
    Write-Host "`n=== $Name ===" -ForegroundColor Cyan
}
function Note([string]$Line) { Write-Host "  $Line" }
function Die([string]$Line) {
    $script:aborted = $Line
    Write-Host "  REFUSING: $Line" -ForegroundColor Red
    throw $Line
}

function Write-SuiteVerdict {
    # The four counts, then every step's outcome next to them. 'not run' is its own
    # column: a step that could not run is not a pass, and a run that cannot say which
    # steps never ran is not reporting a verdict, it is reporting silence.
    $elapsed = [math]::Round(((Get-Date) - $Started).TotalSeconds, 1)
    $ok = @($script:steps | Where-Object { $_.Outcome -eq 'ok' })
    $failed = @($script:steps | Where-Object { $_.Outcome -eq 'failed' })
    $skipped = @($script:steps | Where-Object { $_.Outcome -eq 'not run' })
    $green = ($failed.Count -eq 0) -and ($null -eq $script:aborted)
    Write-Host ''
    if ($green) {
        Write-Host "=== local suite green in ${elapsed}s ===" -ForegroundColor Green
    }
    else {
        Write-Host "=== LOCAL SUITE FAILED in ${elapsed}s ===" -ForegroundColor Red
    }
    Write-Host ("  ran: {0}  passed: {1}  failed: {2}  not run: {3}" -f
        $script:steps.Count, $ok.Count, $failed.Count, $skipped.Count)
    foreach ($step in $script:steps) {
        $line = '  {0,-8} {1} ({2}s)' -f $step.Outcome, $step.Name, $step.Elapsed
        switch ($step.Outcome) {
            'ok' { Write-Host $line -ForegroundColor Green }
            'failed' { Write-Host $line -ForegroundColor Red }
            default { Write-Host $line -ForegroundColor Yellow }
        }
    }
    if ($null -ne $script:aborted) {
        Write-Host "  stopped before the steps finished: $($script:aborted)" -ForegroundColor Red
    }
    if (-not $green) {
        Write-Host '  Fix these before pushing. The rehearsal costs fifty minutes and finds one defect per run.' -ForegroundColor Red
        exit 1
    }
    Write-Host '  This does not replace the launch rehearsal: it proves the code against a scratch database, not the installed product on Windows.' -ForegroundColor Yellow
    exit 0
}

. (Join-Path $PSScriptRoot 'ps-native.ps1')
. (Join-Path $PSScriptRoot 'qa-env.ps1')

# ------------------------------------------------------------------ the refusal
# Said before anything is created, and it is the point of the whole script: this
# loop exists to be safe to run on a machine that has a real pharmacy database.
Phase 'isolation checks (before anything is created)'

$TempRoot = [System.IO.Path]::GetFullPath($env:TEMP)
$Scratch = Join-Path $TempRoot ("pharmaos-qa-" + [guid]::NewGuid().ToString('N').Substring(0, 8))
if (-not [System.IO.Path]::GetFullPath($Scratch).StartsWith($TempRoot, [StringComparison]::OrdinalIgnoreCase)) {
    Die "the scratch directory resolved outside %TEMP% ($Scratch)"
}
Note "scratch cluster: $Scratch (under %TEMP%, deleted at the end)"

# The QA port must be free. If something is already there it is not this script's
# cluster, and running the suite against it is exactly the accident the guard in
# conftest.py cannot see.
$busy = $null
if ($IsWindows) {
    $busy = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
}
else {
    $busy = (& (Join-Path $PgBin 'pg_isready') -h 127.0.0.1 -p $Port 2>&1)
    if ($busy -match 'accepting connections') { $busy = 'listening' } else { $busy = $null }
}
if ($busy) {
    Die "port $Port is already in use. Something else is listening there, so the suite would run against a database this script did not create. Stop it (the installed product uses 55433, so this is not the product) and run again."
}
Note "port $Port is free"

# ------------------------------------------------------------------- toolchain
Phase 'toolchain'

if (-not $PgBin) {
    . (Join-Path $PSScriptRoot 'pg-toolchain.ps1')
    # The requirement picks the directory, not the search order: see
    # tools/pg-toolchain.ps1 for why (scoop's 18.6 in front of the product's 17).
    $PgBin = Resolve-PgBin -Candidates @(
        (Join-Path $env:ProgramFiles 'PharmaOS\resources\pg\bin'),
        (Join-Path $env:ProgramFiles 'PostgreSQL\17\bin'),
        (Join-Path $env:USERPROFILE 'scoop\apps\postgresql\current\bin')
    ) -RequiredMajor 17
}
if (-not $PgBin -or -not (Test-Path $PgBin)) {
    Die "no PostgreSQL bin directory. Pass -PgBin, or install PostgreSQL 17 (scoop install postgresql). The suite needs the server binaries, not only the client: initdb and pg_ctl are used here."
}
$exe = if ($IsWindows) { '.exe' } else { '' }
$InitDb = Join-Path $PgBin "initdb$exe"
$PgCtl = Join-Path $PgBin "pg_ctl$exe"
foreach ($tool in @($InitDb, $PgCtl)) {
    if (-not (Test-Path $tool)) { Die "$tool is missing: $PgBin is not a full PostgreSQL 17 install" }
}
$pgVersion = (& (Join-Path $PgBin "postgres$exe") --version) -join ' '
Note "postgres: $pgVersion ($PgBin)"
if ($pgVersion -notmatch '\b17\.') {
    Die "PostgreSQL 17 is required (found: $pgVersion). The migrations and the backup tests assume 17."
}

# The product's own resolver (pharmaos_api.pg_bin) reads PG_BIN_DIR first and falls back to
# PATH, and the app inherits neither from this script. On the first Windows run nine tests
# failed with "pg_dump not found on PATH - on a device, PG_BIN_DIR must point at the bundled
# PostgreSQL binaries", while this script had already found that same bin directory and
# started a cluster from it. The harness knew where the binaries were; the process it starts
# was never told. Both, because a device bundle sets PG_BIN_DIR and a dev machine finds it on
# PATH, and this script is the one place that has already resolved which it is.
# WINDOWS OPENS FILES WITH THE ANSI CODE PAGE, AND THIS REPOSITORY IS FULL OF ARABIC. Python on Windows
# defaults to the locale's codec for text I/O, which on a hosted runner is cp1252: the first Windows run of this
# suite (53094549695, job 164413501550) aborted at COLLECTION with "UnicodeDecodeError: 'charmap' codec can't
# decode byte 0x8f in position 61269" while reading a stylesheet that carries Arabic comments, and 4042 of 4043
# tests were NOT EXECUTED. The reader that opened it is fixed in the same commit; this flag is the class fix, so
# the next file with Arabic in it cannot stop the suite before it starts.
$env:PYTHONUTF8 = '1'

$env:PG_BIN_DIR = $PgBin
$env:PATH = "$PgBin$([System.IO.Path]::PathSeparator)$env:PATH"

# The venv, from tools/qa-env.ps1: kept OUTSIDE the checkout at a stable path keyed by
# a hash of the dependency inputs, installed from a local wheelhouse with --no-index.
# An ordinary run therefore installs nothing and downloads nothing; only -Prime touches
# the network. The device that runs this suite is on a metered connection.
$base = Get-Command python -ErrorAction SilentlyContinue
if (-not $base) { $base = Get-Command python3 -ErrorAction SilentlyContinue }
if (-not $base) { Die 'python is not on PATH. Python 3.12 is required.' }
$baseVersion = (& $base.Source --version) -join ' '
if ($baseVersion -notmatch '3\.12\.') { Die "Python 3.12 is required (found: $baseVersion)" }
try {
    $VenvPython = Initialize-QaEnv -RepoRoot $RepoRoot -Python $base.Source -Prime:$Prime -Refresh:$Refresh
}
catch {
    Die "the QA environment could not be prepared: $($_.Exception.Message)"
}
$pyVersion = (& $VenvPython --version) -join ' '
Note "python: $pyVersion ($VenvPython)"
if ($pyVersion -notmatch '3\.12\.') { Die "the venv at $VenvPython is not Python 3.12 ($pyVersion); run with -Refresh" }

# ------------------------------------------------------------- the cluster
Phase 'scratch cluster'
try {
    # The cluster must be the one the installer builds, or a local red is a defect
    # this machine invented and a local green proves nothing about a pharmacy. The
    # installer uses ICU ar-EG with no --locale (backup_service._init_staging), so
    # that is what this creates. ICU also removes the OS from the collation, which is
    # why the bundled Windows PostgreSQL is the one that ships it.
    # Earlier this built builtin C.UTF-8 instead, on the belief that Arabic trigram
    # search needed it. It does not: pg_trgm reads the ctype, and builtin C.UTF-8 has
    # ctype C, where show_trgm of Arabic is empty - measured. Search matches on the
    # ASCII key pharmaos_search_key(), which is ctype-independent. The old form gives
    # datlocprovider='b', datlocale='C.UTF-8', datcollate/datctype='C' on
    # both platforms, which is what the Arabic search tests need.
    $initDbRun = Invoke-Native -FilePath $InitDb -Label 'initdb' -TimeoutSeconds 300 -Arguments @(
        '-D', $Scratch, '-U', 'postgres', '-A', 'trust', '-E', 'UTF8',
        # The same contract the installer uses (backup_service._init_staging): ICU
        # ar-EG and no --locale. builtin C.UTF-8 gave a ctype of C, which made Arabic
        # trigrams empty here while the shipped database behaved differently - a local
        # red that could not happen in a pharmacy, and a local green that proved
        # nothing about Arabic search.
        '--locale-provider=icu', '--icu-locale=ar-EG'
    )
    if ($initDbRun.Code -ne 0) {
        # initdb writes straight to this log, so its own words are a few lines above.
        # A gate that replaces the reason with a guess costs a whole run to understand,
        # and a gate that swallows the reason costs two.
        Die "initdb failed in $Scratch (ICU needs a PostgreSQL 17 build with ICU, which the bundled Windows binaries are); initdb's own error is in the log above"
    }
    Note 'initdb done (trust auth, UTF8, ICU ar-EG - the installer contract; Arabic search matches on the ASCII key, not on the ctype)'

    # -w waits for the server to accept connections; the port is the QA port the
    # suite's guard insists on.
    # NOT $started: PowerShell variable names are case-insensitive, so a $started here
    # is the same variable as the $Started timestamp at the top of the file, and this
    # assignment replaced it with a PSCustomObject. The closing elapsed-time line then
    # threw 'Cannot find an overload for op_Subtraction and the argument count: 2' and
    # the run lost its verdict block - which is why the first Windows run had no counts.
    $pgStart = Invoke-Native -FilePath $PgCtl -Label 'pg_ctl start' -TimeoutSeconds 120 -Arguments @(
        '-D', $Scratch, '-l', (Join-Path $Scratch 'server.log'),
        '-o', "-p $Port -c listen_addresses=127.0.0.1", '-w', 'start'
    )
    if ($pgStart.Code -ne 0) {
        $log = if (Test-Path (Join-Path $Scratch 'server.log')) { Get-Content (Join-Path $Scratch 'server.log') -Tail 20 | Out-String } else { 'no server log' }
        Die "the scratch cluster did not start:`n$log"
    }
    $ClusterStarted = $true
    Note "started on 127.0.0.1:$Port"

    # From inside the server, not from the command line: the data directory it is
    # actually serving must be the scratch one. This is the check that would have
    # caught every way of pointing this at the wrong cluster.
    $Check = @"
import asyncio, sys
import asyncpg

async def main():
    conn = await asyncpg.connect('postgresql://postgres@127.0.0.1:$Port/postgres')
    data_dir = await conn.fetchval('SHOW data_directory')
    db = await conn.fetchval('SELECT current_database()')
    port = await conn.fetchval('SELECT inet_server_port()')
    await conn.close()
    print(f'{data_dir}|{db}|{port}')

asyncio.run(main())
"@
    $CheckFile = Join-Path $Scratch 'check.py'
    Set-Content -LiteralPath $CheckFile -Value $Check -Encoding UTF8
    $probe = (& $VenvPython $CheckFile) -join ''
    if ($LASTEXITCODE -ne 0) { Die 'could not query the scratch cluster' }
    $parts = $probe.Trim().Split('|')
    $servedDir = [System.IO.Path]::GetFullPath($parts[0])
    if ($servedDir -ne [System.IO.Path]::GetFullPath($Scratch)) {
        Die "the server on port $Port is serving $servedDir, not the scratch directory. Stop everything and look before running this again."
    }
    if ($parts[2] -ne "$Port") { Die "the server reports port $($parts[2]), expected $Port" }
    Note "the server itself confirms: data_directory=$servedDir port=$($parts[2])"

    $created = Invoke-Native -FilePath (Join-Path $PgBin "createdb$exe") -Label 'createdb' -TimeoutSeconds 60 -Arguments @(
        '-h', '127.0.0.1', '-p', "$Port", '-U', 'postgres', 'pharmaos_qa_test'
    )
    # A second run against a kept cluster may already have it.
    if ($created.Code -ne 0) { Note 'pharmaos_qa_test already exists in the scratch cluster' }
    Note 'database pharmaos_qa_test created (the name carries _qa_, which the suite requires)'

    # Asserted from the catalogue, not trusted from the flags: a plain C collation
    # here fails two Arabic search tests for reasons that have nothing to do with
    # the product.
    # THE GUARD IS A PROBE NOW, NOT A FIELD. It used to read datcollate|provider|datlocale and
    # refuse anything without the string "UTF-8" in it - which passed a builtin C.UTF-8 cluster
    # whose ctype was C (show_trgm of Arabic came back empty) and refused an ICU ar-EG cluster on
    # a runner whose OS locale filled datcollate with 1252. A field is a proxy; the database is
    # the thing. So this asks the database to do the three jobs the field was standing in for,
    # and fails on the answers rather than on the spelling.
    #
    # One. ORDERING. A pair where ICU and a C byte sort disagree: ICU orders 'a' before 'B', a
    #   byte sort puts 'B' (0x42) first. Expected result written in, so it cannot pass by accident.
    # Two. CLASSIFICATION. A case-insensitive match that must succeed - a ctype that has stopped
    #   classifying fails here instead of being assumed.
    # Three. TRIGRAMS. show_trgm of an Arabic word must be non-empty and an Arabic pattern must
    #   find its row. This is the assertion that would have caught the C.UTF-8 cluster.
    $ProbeFile = Join-Path $Scratch 'collate-probe.py'
    Set-Content -LiteralPath $ProbeFile -Encoding UTF8 -Value @"
import asyncio
import asyncpg


async def main() -> None:
    conn = await asyncpg.connect('postgresql://postgres@127.0.0.1:$Port/pharmaos_qa_test')
    row = await conn.fetchrow(
        "SELECT datcollate, datlocprovider, datlocale FROM pg_database "
        "WHERE datname = 'pharmaos_qa_test'"
    )
    print('COLLATION ' + ('|'.join(str(row[k]) for k in ('datcollate', 'datlocprovider', 'datlocale')) if row else 'MISSING'))

    ordering = await conn.fetchval("SELECT 'a' < 'B'")
    print('ORDERING ' + ('pass' if ordering else 'fail') + " ('a' < 'B' expected true under ICU, false under a byte sort)")

    classification = await conn.fetchval("SELECT 'PharmaOS' ILIKE '%pharmaos%'")
    print('CLASSIFICATION ' + ('pass' if classification else 'fail') + " (case-insensitive match expected true)")

    arabic_ilike = await conn.fetchval("SELECT 'صيدلية النور' ILIKE '%صيدلية%'")
    print('ARABIC-MATCH ' + ('pass' if arabic_ilike else 'fail') + ' (Arabic pattern must find its row)')

    # NO TRIGRAM ASSERTION HERE, and the reason is measured rather than assumed: show_trgm of an
    # Arabic word comes back EMPTY on a correct ICU ar-EG cluster as well as on a C one - tested
    # on both tonight. pg_trgm classifies by ctype, and this product does not search Arabic with
    # trigrams: it folds Arabic into an ASCII key with pharmaos_search_key() and searches that.
    # The product-level assertion lives after the migrations, where that function exists.

    await conn.close()


asyncio.run(main())
"@
    $probe = @(& $VenvPython $ProbeFile)
    $probeText = ($probe -join "`n").Trim()
    foreach ($line in $probe) { Note ("  probe: " + $line) }
    $collate = ($probe | Where-Object { $_ -like 'COLLATION *' } | Select-Object -First 1) -replace '^COLLATION ', ''
    $failed = @($probe | Where-Object { $_ -match '^(ORDERING|CLASSIFICATION|ARABIC-MATCH) fail' })
    if (-not $collate -or $collate -eq 'MISSING') {
        Die "the QA database is missing: the probe could not read its collation. Nothing about this environment can be trusted."
    }
    if ($failed.Count -gt 0) {
        Die ("the QA database does not behave the way the suite needs, measured rather than inferred:`n" + ($failed -join "`n") + "`ncluster: $collate")
    }
    Note "collation: $collate (probe: ordering, classification and Arabic match all passed)"

    $env:TEST_DATABASE_URL = "postgresql://postgres@127.0.0.1:$Port/pharmaos_qa_test"
    $env:DATABASE_URL = $env:TEST_DATABASE_URL

    Phase 'migrations'
    Push-Location $RepoRoot
    try { & $VenvPython (Join-Path $RepoRoot 'tools\apply-migrations.py') --database-url $env:TEST_DATABASE_URL --repo-root $RepoRoot }
    finally { Pop-Location }
    if ($LASTEXITCODE -ne 0) { Die 'the migrations did not apply; the suite would run against a partial schema' }

    # THE ARABIC SEARCH ASSERTION, ONCE THE FUNCTION IT IS ABOUT EXISTS. show_trgm of Arabic is
    # empty on every cluster we can build, so the trigram check that used to sit in the probe
    # would fail a correct database; this asks the product's own path instead - the fold that
    # turns Arabic into the ASCII key search actually matches on - and requires two spellings of
    # the same name to fold together, which is the property Arabic search depends on.
    $SearchProbe = Join-Path $Scratch 'search-probe.py'
    Set-Content -LiteralPath $SearchProbe -Encoding UTF8 -Value @"
import asyncio
import asyncpg


async def main() -> None:
    conn = await asyncpg.connect('postgresql://postgres@127.0.0.1:$Port/pharmaos_qa_test')
    key = await conn.fetchval("SELECT pharmaos_search_key('صيدلية النور')")
    folded = await conn.fetchval("SELECT pharmaos_search_key('أحمد') = pharmaos_search_key('احمد')")
    ascii_only = key is not None and all(ord(ch) < 128 for ch in key)
    print('SEARCH-KEY ' + ('pass' if (key and ascii_only and folded) else 'fail') + f' (key={key!r} ascii={ascii_only} folds-variants={folded})')

    # THE OTHER DIRECTION, which the positive case cannot see. A fold fails in two ways: it can
    # stop folding (two spellings of one name key apart, and a misspelling finds nothing) or it
    # can fold too much (two names that are different medicines key together, and a search
    # returns the wrong drug while looking correct). The pair below is two real, distinct
    # medicines whose Arabic names differ by a real letter - prednisolone/prednisone and
    # loratadine/lorazepam - and they must not collide. Measured on this tree before shipping
    # this line: QCQKQ2QIQZQ2QLQ1QXQ1QZ vs QCQKQ2QIQZQ2QLQ1QZ, and QXQ1QKQBQDQBQIQ2QZ vs
    # QXQ1QKQBQLQ2QCQBQY, so neither pair collides. The alphabet assertion is the same check
    # over the whole population rather than a sample: each of the 28 Arabic letters must key to
    # its own token, so no letter can ever be folded into another one.
    apart = await conn.fetchval(
        "SELECT pharmaos_search_key('بريدنيزولون') <> pharmaos_search_key('بريدنيزون')"
        " AND pharmaos_search_key('لوراتادين') <> pharmaos_search_key('لورازيبام')"
    )
    alphabet = await conn.fetchval(
        "SELECT count(DISTINCT pharmaos_search_key(l)) FROM unnest(string_to_array("
        "'ا ب ت ث ج ح خ د ذ ر ز س ش ص ض ط ظ ع غ ف ق ك ل م ن ه و ي', ' ')) l"
    )
    print('SEARCH-KEY-DISTINCT ' + ('pass' if (apart and alphabet == 28) else 'fail')
          + f' (different-medicines-stay-apart={apart} alphabet-keys={alphabet}/28)')
    await conn.close()


asyncio.run(main())
"@
    $probeLines = @(& $VenvPython $SearchProbe)
    foreach ($line in $probeLines) { Note ("  probe: " + $line) }
    if (@($probeLines | Where-Object { $_ -match '^SEARCH-KEY(-DISTINCT)? fail' }).Count -gt 0) {
        Die ("the Arabic search path does not fold as the product requires:`n" + ($probeLines -join "`n"))
    }

    # ------------------------------------------------------------------ the checks
    $failures = @()
    function Run-Step([string]$Name, [string]$WorkingDir, [string[]]$Command) {
        Phase $Name
        $stepStart = Get-Date
        Push-Location $WorkingDir
        try { & $Command[0] @($Command[1..($Command.Count - 1)]) }
        finally { Pop-Location }
        $code = $LASTEXITCODE
        $elapsed = [math]::Round(((Get-Date) - $stepStart).TotalSeconds, 1)
        # 78 is EX_CONFIG: the step is saying 'I could not run here' and naming what is
        # missing. That is neither a pass nor a failure, and collapsing it into either is
        # how a gate that never ran gets read as green.
        if ($code -eq 78) {
            Write-Host "  NOT RUN $Name (exit 78, ${elapsed}s)" -ForegroundColor Yellow
            $script:steps += [pscustomobject]@{ Name = $Name; Outcome = 'not run'; Elapsed = $elapsed }
        }
        elseif ($code -ne 0) {
            Write-Host "  FAILED $Name (exit $code, ${elapsed}s)" -ForegroundColor Red
            $script:failures += "$Name (exit $code)"
            $script:steps += [pscustomobject]@{ Name = $Name; Outcome = 'failed'; Elapsed = $elapsed }
        }
        else {
            Write-Host "  ok $Name (${elapsed}s)" -ForegroundColor Green
            $script:steps += [pscustomobject]@{ Name = $Name; Outcome = 'ok'; Elapsed = $elapsed }
        }
    }

    if (-not $SkipLint) {
        # THE RATCHETED GATE, NOT PLAIN RUFF. Plain `ruff check` on this tree reports the
        # recorded backlog - 397 findings on 24 Dec - and exits 1, so this suite was red on
        # arrival for reasons nobody was working on, and a step that is red on arrival is a
        # step people learn to skip. check_ruff.py --ratchet is the instrument CI already
        # runs, with the same population and the same pinned ruff; it prints the numbers and
        # fails only when a file or the total rises. One property, one instrument: two
        # populations measuring the same lint debt is how a green tick stops meaning anything.
        Run-Step 'ruff ratchet' $RepoRoot @($VenvPython, 'tools/lint-rules/check_ruff.py', '--ratchet', 'tools/lint-rules/ruff.ratchet.json')
        Run-Step 'black --check' $ApiDir @($VenvPython, '-m', 'black', '--check', 'src', 'tests')
        # --config for the same reason as in queue-check.yml: a path outside
        # apps/api moves black's configuration root to the repository root, which
        # has no pyproject.toml, and the check would run at line-length 88.
        Run-Step 'black --check (catalogue tools)' $ApiDir @($VenvPython, '-m', 'black', '--check', '--config', 'pyproject.toml', $CatalogTools)
        # Same for the type debt: check-api-types.mjs holds the per-file budget
        # (tools/design-rules/api-types-budget.json) and it exits 78 with the reason when no
        # interpreter has mypy, which Run-Step now reports as 'not run' rather than as a pass
        # or a failure. Plain `mypy src` was a second, stricter population - 130 errors in 43
        # files against a budget of 98 in 25 - and a suite that measures a different
        # population from the gate cannot say whether the gate would pass.
        Run-Step 'api types (mypy budget)' $RepoRoot @('node', 'tools/design-rules/check-api-types.mjs', '--python', $VenvPython)
    }
    else {
        foreach ($skippedName in @('ruff ratchet', 'black --check', 'black --check (catalogue tools)', 'api types (mypy budget)')) {
            Write-Host "  NOT RUN $skippedName (-SkipLint)" -ForegroundColor Yellow
            $script:steps += [pscustomobject]@{ Name = $skippedName; Outcome = 'not run'; Elapsed = 0 }
        }
    }

    # -ra, NOT ONLY -q. A log that names failures and stays silent about everything else cannot say
    # what passed, and on 22 Dec that cost the branch-guard test its verdict: it was green and the
    # artifact could not show it, because pytest prints passed and skipped names only under -ra.
    # A run whose log cannot answer "did this test run, and how did it end" is an instrument that
    # reports silence, and silence reads as fine.
    # PYTEST'S OWN TEMP ROOT MOVES OUT OF %TEMP%. Measured 24 Dec 2026 on the Windows suite: initdb,
    # asked to create .../pytest-of-runneradmin/pytest-0/<test>/pgdata, failed with
    #   could not create directory ".../pytest-of-runneradmin/pytest-0": File exists
    # - naming its great-grandparent, a directory pytest had already made. Whether the cause is an
    # ACL the child does not inherit or a path it cannot traverse, the answer is the same: put the
    # clusters where this script owns the tree, and print where that is so the next reader can look.
    $pytestBase = Join-Path (Get-QaHome) 'pytest-run'
    if (Test-Path -LiteralPath $pytestBase) { Remove-Item -Recurse -Force -LiteralPath $pytestBase -ErrorAction SilentlyContinue }
    New-Item -ItemType Directory -Force -Path $pytestBase | Out-Null
    Note "pytest basetemp: $pytestBase (clusters are created here, not under %TEMP%)"
    # AND THE ACL, PRINTED BESIDE IT. If the move fixes the restore tests, the path was the problem;
    # if it does not, the ACL is - and this is the output that says which entry is missing, from the
    # same run. A diagnosis that costs another suite cycle is not a diagnosis.
    if ($IsWindows) {
        Note 'icacls on the basetemp this run uses:'
        & icacls $pytestBase 2>&1 | ForEach-Object { Note "  $_" }
        $oldRoot = Join-Path ([System.IO.Path]::GetFullPath($env:TEMP)) "pytest-of-$env:USERNAME"
        if (Test-Path -LiteralPath $oldRoot) {
            Note "icacls on $oldRoot (where initdb failed):"
            & icacls $oldRoot 2>&1 | ForEach-Object { Note "  $_" }
        }
        else { Note "no $oldRoot on this runner - the previous failure had a different temp root" }
    }
    # No -q on this line: -v comes from [tool.pytest.ini_options] addopts, and a -q here would
    # cancel it back to dots - measured, not assumed (see that comment).
    $pytest = @($VenvPython, '-m', 'pytest', 'tests', '-ra', "--basetemp=$pytestBase")
    if ($Only) { $pytest += @('-k', $Only) }
    if ($PytestArgs) { $pytest += $PytestArgs.Split(' ') }
    Run-Step 'pytest (apps/api)' $ApiDir $pytest
    Run-Step 'pytest (tools/license-cli)' (Join-Path $RepoRoot 'tools\license-cli') @($VenvPython, '-m', 'pytest', 'tests', '-ra', "--basetemp=$pytestBase-licence")
}
finally {
    # Always. A scratch cluster left running holds the QA port and the next run
    # then refuses to start, which looks like a broken script rather than a leftover.
    if ($ClusterStarted) {
        Phase 'teardown'
        $pgStop = Invoke-Native -FilePath $PgCtl -Label 'pg_ctl stop' -TimeoutSeconds 120 -Arguments @(
            '-D', $Scratch, '-m', 'fast', '-w', 'stop'
        )
        Note "cluster stopped (pg_ctl exit $($pgStop.Code))"
    }
    if (-not $Keep -and $Scratch -and (Test-Path $Scratch)) {
        Remove-Item -Recurse -Force $Scratch -ErrorAction SilentlyContinue
        Note 'scratch cluster deleted'
    }
    elseif ($Keep -and $Scratch) { Note "kept: $Scratch" }
    # Last, and inside the finally: a Die() throws, so anything after the try/finally is
    # skipped on the runs that most need a verdict - the ones that stopped early.
    Write-SuiteVerdict
}
