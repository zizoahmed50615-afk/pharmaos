# The selection rule in tools/pg-toolchain.ps1, exercised without a real install:
# fabricated bin directories whose postgres only reports a version.
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'pg-toolchain.ps1')

$root = Join-Path ([System.IO.Path]::GetTempPath()) ("pg-toolchain-" + [guid]::NewGuid().ToString('N').Substring(0, 8))
$failures = 0
function New-FakePg {
    param([string]$Name, [string]$Version)
    $dir = Join-Path $root $Name
    New-Item -ItemType Directory -Path $dir -Force | Out-Null
    New-Item -ItemType File -Path (Join-Path $dir 'pg_ctl') -Force | Out-Null
    New-Item -ItemType File -Path (Join-Path $dir 'pg_ctl.exe') -Force | Out-Null
    $postgres = Join-Path $dir 'postgres'
    Set-Content -Path $postgres -Value "#!/bin/sh`necho 'postgres (PostgreSQL) $Version'"
    & chmod +x $postgres
    $postgresExe = Join-Path $dir 'postgres.exe'
    Set-Content -Path $postgresExe -Value "#!/bin/sh`necho 'postgres (PostgreSQL) $Version'"
    & chmod +x $postgresExe
    return $dir
}
function Check {
    param([string]$What, [string]$Got, [string]$Want)
    if ($Got -eq $Want) {
        Write-Host "  ok   $What" -ForegroundColor Green
    }
    else {
        Write-Host "  FAIL $What - got '$Got', wanted '$Want'" -ForegroundColor Red
        $script:failures++
    }
}

try {
    $eighteen = New-FakePg -Name 'scoop18' -Version '18.6'
    $seventeen = New-FakePg -Name 'product17' -Version '17.11'

    # The runner's real shape: the newer install is first in the search order.
    Check 'a newer PostgreSQL earlier in the order does not win' `
        (Resolve-PgBin -Candidates @($eighteen, $seventeen) -RequiredMajor 17) $seventeen
    # Order still decides among equals.
    Check 'the first 17 wins when several are 17' `
        (Resolve-PgBin -Candidates @($seventeen, $eighteen) -RequiredMajor 17) $seventeen
    # Nothing is 17: return something real so the refusal names it.
    Check 'with no 17 at all, the first existing install comes back' `
        (Resolve-PgBin -Candidates @($eighteen) -RequiredMajor 17) $eighteen
    # A candidate directory that does not exist is skipped, not fatal.
    Check 'a missing candidate is skipped' `
        (Resolve-PgBin -Candidates @((Join-Path $root 'nope'), $seventeen) -RequiredMajor 17) $seventeen
    Check 'nothing found at all is null' `
        ([string](Resolve-PgBin -Candidates @((Join-Path $root 'nope')) -RequiredMajor 17)) ''
}
finally {
    Remove-Item -Recurse -Force $root -ErrorAction SilentlyContinue
}

if ($failures -gt 0) {
    Write-Host "`npg-toolchain: $failures check(s) failed" -ForegroundColor Red
    exit 1
}
Write-Host "`npg-toolchain: every check passed" -ForegroundColor Green
