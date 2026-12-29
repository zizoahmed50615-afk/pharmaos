# Which PostgreSQL the suite runs against.
#
# The suite needs PostgreSQL 17 exactly: the migrations and the backup tests assume
# it. A machine can have a newer PostgreSQL installed by something else and still be
# a correct place to run this suite. On the self-hosted runner that is exactly what
# happened - scoop's PostgreSQL 18.6 sits first in the search order, the product's
# own 17 sits in Program Files, and the run refused at the toolchain gate with
# "found: postgres (PostgreSQL) 18.6" (ci.yml run 49381371429).
#
# So the requirement picks the directory, not the order: the first candidate whose
# postgres reports 17. If none is 17, the first candidate that exists is returned, so
# the refusal downstream can still name a real install.

function Get-PgMajor {
    param([Parameter(Mandatory)][string]$BinDir)
    $exe = if ($IsWindows) { '.exe' } else { '' }
    $postgres = Join-Path $BinDir "postgres$exe"
    if (-not (Test-Path $postgres)) { return $null }
    $version = (& $postgres --version) -join ' '
    if ($version -match '(\d+)\.') { return [int]$Matches[1] }
    return $null
}

function Resolve-PgBin {
    param(
        [string[]]$Candidates = @(),
        [string]$RequiredMajor = 17
    )
    $exe = if ($IsWindows) { '.exe' } else { '' }
    $existing = @()
    foreach ($candidate in $Candidates) {
        if ([string]::IsNullOrWhiteSpace($candidate)) { continue }
        if ((Test-Path (Join-Path $candidate "pg_ctl$exe")) -or (Test-Path (Join-Path $candidate 'pg_ctl'))) {
            $existing += $candidate
        }
    }
    if (-not $existing) {
        $cmd = Get-Command pg_ctl -ErrorAction SilentlyContinue
        if ($cmd) { $existing += (Split-Path -Parent $cmd.Source) }
    }
    foreach ($candidate in $existing) {
        if ((Get-PgMajor $candidate) -eq $RequiredMajor) { return $candidate }
    }
    if ($existing) { return $existing[0] }
    return $null
}
