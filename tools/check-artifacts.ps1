<#
.SYNOPSIS
The artifact gates: the shipped wheel, the SBOM, and the advisory scan.

.DESCRIPTION
These three ran in ci.yml on ubuntu-latest and have never executed a step on this
account - the hosted runners are not available to it. They are run here, unchanged in
what they prove, on the self-hosted runner:

  1. Wheel: build the real wheel, prove it carries the breached-password list, then
     install it into a throwaway venv and read the list from THERE. Every other check
     installs the source tree editable, so only this one says anything about what a
     pharmacy device actually gets.
  2. SBOM: --check first (a lockfile that no longer resolves a declared dependency must
     fail here rather than produce a clean scan of an incomplete document), then write
     the document.
  3. Advisory scan (OSV): report-only, exactly as ci.yml had it. A failing step on a
     known, tracked major would leave every build red and teach people to ignore it.
#>
param([string]$Python = 'python')

$ErrorActionPreference = 'Stop'
$RepoRoot = Split-Path -Parent $PSScriptRoot
$ApiDir = Join-Path $RepoRoot 'apps\api'
. (Join-Path $PSScriptRoot 'ps-native.ps1')

$failures = 0
function Step([string]$Name) { Write-Host "`n=== $Name ===" -ForegroundColor Cyan }
function Pass([string]$What) { Write-Host "  PASS  $What" -ForegroundColor Green }
function Fail([string]$What) { Write-Host "  FAIL  $What" -ForegroundColor Red; $script:failures++ }

Step 'toolchain'
$pyVersion = (& $Python --version) -join ' '
Write-Host "  python: $pyVersion ($((Get-Command $Python).Source))"

# ------------------------------------------------------------------ the wheel
Step 'gate 1: the shipped wheel carries the breach list'
    $build = Invoke-Native -FilePath $Python -Label 'build wheel' -TimeoutSeconds 600 -WorkingDirectory $ApiDir -Arguments @(
        '-m', 'build', '--wheel', '--outdir', 'dist'
    )
    if ($build.Code -ne 0) {
        Fail "python -m build exited $($build.Code) (its output is above)"
    }
    else {
        $wheel = Get-ChildItem (Join-Path $ApiDir 'dist\pharmaos_api-*.whl') -ErrorAction SilentlyContinue |
            Sort-Object LastWriteTime -Descending | Select-Object -First 1
        if (-not $wheel) { Fail 'no wheel was produced in apps/api/dist' }
        else {
            Write-Host "  wheel: $($wheel.Name) ($([math]::Round($wheel.Length / 1MB, 1)) MB)"
            $verify = Invoke-Native -FilePath $Python -Label 'verify_wheel_contents' -TimeoutSeconds 120 -WorkingDirectory $ApiDir -Arguments @(
                'scripts/verify_wheel_contents.py', $wheel.FullName
            )
            if ($verify.Code -eq 0) { Pass 'verify_wheel_contents.py' }
            else { Fail "verify_wheel_contents.py exited $($verify.Code)" }

            # And read the list the way the app reads it, from the installed wheel and
            # not from the checkout: run from a directory that cannot satisfy the import.
            $venv = Join-Path ([System.IO.Path]::GetTempPath()) ("wheelvenv-" + [guid]::NewGuid().ToString('N').Substring(0, 8))
            $made = Invoke-Native -FilePath $Python -Label 'venv for the wheel' -TimeoutSeconds 180 -Arguments @('-m', 'venv', $venv)
            if ($made.Code -ne 0) { Fail 'could not create the throwaway venv' }
            else {
                $venvPython = Join-Path $venv $(if ($IsWindows) { 'Scripts\python.exe' } else { 'bin/python' })
                $installed = Invoke-Native -FilePath $venvPython -Label 'install the wheel' -TimeoutSeconds 600 -Arguments @(
                    '-m', 'pip', 'install', '--quiet', $wheel.FullName
                )
                if ($installed.Code -ne 0) { Fail "installing the wheel exited $($installed.Code)" }
                else {
                    # Run from a directory that cannot satisfy the import, so the
                    # list can only come from the installed wheel.
                    $probe = Invoke-Native -FilePath $venvPython -Label 'read the breach list' -TimeoutSeconds 120 -WorkingDirectory ([System.IO.Path]::GetTempPath()) -Arguments @(
                        '-c', "from pharmaos_api.security.passwords import common_passwords; w = common_passwords(); assert len(w) >= 9000, len(w); assert 'password' in w; print('installed wheel breach list:', len(w), 'entries')"
                    )
                    if ($probe.Code -eq 0) { Pass "the installed wheel reads the full list" }
                    else { Fail "reading the list from the installed wheel exited $($probe.Code)" }
                }
                Remove-Item -Recurse -Force $venv -ErrorAction SilentlyContinue
            }
        }
    }

# ------------------------------------------------------------------ the SBOM
Step 'gate 2: SBOM drift, then the document'
$check = Invoke-Native -FilePath $Python -Label 'generate_sbom --check' -TimeoutSeconds 300 -WorkingDirectory $ApiDir -Arguments @(
    'scripts/generate_sbom.py', '--check'
)
if ($check.Code -eq 0) { Pass 'generate_sbom.py --check (pins and lockfile agree)' }
else { Fail "generate_sbom.py --check exited $($check.Code) (its output is above)" }

# THE DRIFT IS COMPARED, NOT OVERWRITTEN. This gate was named "SBOM drift" and could not fail: it
# regenerated the document and printed PASS whatever the committed copy said. Measured 1 Jan 2027 - the
# committed SBOM was generated on 19 Dec 2026 and carried 1242 components while the lockfile resolved
# 1366, so three weeks of dependency movement had produced no red anywhere. The document is deterministic
# (its timestamp is the commit date), so a difference between the committed copy and the regenerated one
# is a difference about this tree, not about when the gate ran.
# BY CONTENT, NOT BY BYTES, AND NOT BY OVERWRITING THE FILE. The first version of this comparison
# read the committed document as text, regenerated over it, and compared the two strings. On 1 Jan 2027
# that failed with "1366 component(s) committed, 1366 resolved from the lockfile" - equal counts, and a
# fresh generation on a Linux checkout is byte-identical to the committed file. The difference was the
# line ending a Windows checkout hands PowerShell, so the gate fired on the platform rather than on the
# tree, and it also wrote into the working tree it was measuring.
#
# apps/api/scripts/sbom_drift.py compares what the document is for - every component's identity, version
# and licence - regenerating into a temporary file, and names the component that moved. Proven both ways
# on 1 Jan 2027: on this tree it prints "sbom_drift: OK - the committed SBOM describes this tree: 1366
# component(s), each with the licence the lockfile resolves"; with one component deleted from the
# committed document it exits 1 with "1 missing" and names pkg:pypi/fastapi@0.139.0.
$drift = Invoke-Native -FilePath $Python -Label 'sbom_drift --check' -TimeoutSeconds 300 -WorkingDirectory $ApiDir -Arguments @(
    'scripts/sbom_drift.py', '--check'
)
if ($drift.Code -eq 0) {
    Pass 'pharmaos-sbom.cdx.json describes this tree (component identity, version and licence)'
} else {
    Fail "the committed SBOM does not describe this tree: sbom_drift.py exited $($drift.Code) and its own message is above"
}

# ------------------------------------------------------- the advisory scan
Step 'gate 3: dependency advisory scan (OSV, report-only as in ci.yml)'
$scan = Invoke-Native -FilePath $Python -Label 'dependency_scan.py' -TimeoutSeconds 300 -Arguments @(
    (Join-Path $RepoRoot 'tools\dependency_scan.py')
)
switch ($scan.Code) {
    0 { Pass 'no shipping advisory (or dev-only ones only)' }
    1 { Write-Host '  REPORT-ONLY  a shipping package has a HIGH or CRITICAL advisory (this step does not fail the job, exactly as in ci.yml)' -ForegroundColor Yellow }
    2 { Write-Host '  REPORT-ONLY  the scan could not run - an unreachable OSV is not a pass, so read the output above' -ForegroundColor Yellow }
    default { Write-Host "  REPORT-ONLY  dependency_scan.py exited $($scan.Code)" -ForegroundColor Yellow }
}

if ($failures -gt 0) {
    Write-Host "`nartifacts: $failures gate(s) failed" -ForegroundColor Red
    exit 1
}
Write-Host "`nartifacts: every gate passed" -ForegroundColor Green
