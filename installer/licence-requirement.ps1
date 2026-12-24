<#
Decide what a missing rehearsal licence MEANS on this machine.

The condition is not "no licence, warn". A GitHub-hosted runner is a new device every run,
so a licence bound to its HWID is worthless the next time, and it cannot be minted there:
issuing one needs the vendor signing key and that key must not live on a runner. No licence
on a hosted runner is NOT MEASURED - its own outcome, neither a pass nor a red.

A persistent machine can hold a licence: a self-hosted runner, a pharmacy's own box, the
machine the installer is being rehearsed on for real. There, no licence is a configuration
gap somebody has to close, and reporting it as NOT MEASURED would turn "nobody activated
this machine" into "there was nothing to measure" - which is how a device ships unlicensed.
So on a machine that could have had one, the missing licence FAILS.

Two branches, both asserted by -SelfTest, because a run only ever takes one of them.
#>
param([switch]$SelfTest)

function Get-LicenceRequirement {
    param(
        [Parameter(Mandatory)][bool]$HasLicence,
        [string]$RunnerEnvironment = ''
    )
    if ($HasLicence) { return 'measured' }
    # GitHub-hosted runners set RUNNER_ENVIRONMENT=github-hosted. Anything else - a
    # self-hosted runner, a machine somebody set up by hand - persists between runs.
    if ($RunnerEnvironment -eq 'github-hosted') { return 'not-measured' }
    return 'fail'
}

function Test-LicenceRequirement {
    $cases = @(
        @{ Has = $true;  Env = 'github-hosted'; Want = 'measured';     Why = 'a licence was handed in, so it is measured wherever it runs' },
        @{ Has = $true;  Env = '';              Want = 'measured';     Why = 'a licence was handed in on a persistent machine' },
        @{ Has = $false; Env = 'github-hosted'; Want = 'not-measured'; Why = 'no licence on a new device every run: nothing to measure' },
        @{ Has = $false; Env = '';              Want = 'fail';         Why = 'no licence on a machine that could hold one: a gap, not an absence' }
    )
    $failed = 0
    foreach ($case in $cases) {
        $got = Get-LicenceRequirement -HasLicence $case.Has -RunnerEnvironment $case.Env
        if ($got -ne $case.Want) {
            Write-Host "FAIL licence requirement: HasLicence=$($case.Has) RUNNER_ENVIRONMENT='$($case.Env)' gave '$got', wanted '$($case.Want)' - $($case.Why)"
            $failed++
        }
        else {
            Write-Host "ok   licence requirement: HasLicence=$($case.Has) RUNNER_ENVIRONMENT='$($case.Env)' -> $got"
        }
    }
    if ($failed -gt 0) { throw "$failed licence-requirement case(s) failed" }
    Write-Host "licence requirement: all four cases hold, both branches included"
}

if ($SelfTest) { Test-LicenceRequirement }
