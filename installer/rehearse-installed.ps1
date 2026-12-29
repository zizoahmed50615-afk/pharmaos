<#
.SYNOPSIS
Run the launch rehearsal against the PharmaOS already installed on this machine.
No build, no download, no install.

.DESCRIPTION
The installer artifact does not change when the rehearsal script changes, so a
script fix should not cost a forty-minute rebuild. This entry point takes the
product that is already installed and drives the rehearsal script from the tree
under test against it.

What it does NOT prove, said here and printed on every run:
  - It does not re-prove the install. Nothing is downloaded, nothing is installed,
    so a defect in the installer itself cannot appear in a run started this way.
  - It runs the script from THIS tree, not from the build. The tree's commit is
    printed next to the installed build's hash so the pairing is visible: a script
    that is newer than the installed build is being tested against an older product.
A fast run must never be read as a full one. The gate stays the workflow run that
builds the installer and installs it.

The device is driven exclusively, the same caveat launch-rehearsal.ps1 prints: the
rehearsal uses the machine's PharmaOS data root and its own ports. -Clean resets
the device first and deletes that data root, which is what a scratch machine wants
and what a machine somebody uses does not.

.EXAMPLE
pwsh -NoProfile -File installer/rehearse-installed.ps1 -CollectFailures
  Diagnostic pass: steps 5 to 10 collect failures instead of stopping at the first.

.EXAMPLE
pwsh -NoProfile -File installer/rehearse-installed.ps1 -Clean
  Full strict rehearsal on a scratch machine, from step 0.
#>
param(
    # Where the product is installed. Empty: resolved from the uninstall entry,
    # then %ProgramFiles%\PharmaOS.
    [string]$InstallDir = "",
    # Diagnostic only: steps 5-10 collect failures and carry on. Not the gate.
    [switch]$CollectFailures,
    # Reset the device first (deletes its data root). Scratch machines only.
    [switch]$Clean,
    # Optional installer, for the reinstall check in step 2. Without it that check
    # prints that it was skipped.
    [string]$InstallerSetup = ""
)

$ErrorActionPreference = 'Stop'
$RepoRoot = Split-Path -Parent $PSScriptRoot
$Rehearsal = Join-Path $PSScriptRoot 'launch-rehearsal.ps1'

function Write-Caveat([string]$Line) { Write-Host "  $Line" -ForegroundColor Yellow }

if (-not (Test-Path -LiteralPath $Rehearsal)) { throw "the rehearsal script is not in this tree: $Rehearsal" }

# ---------------------------------------------------------------- the install
if (-not $InstallDir) {
    $InstallDir = $env:PHARMAOS_INSTALL_DIR
}
if (-not $InstallDir) {
    $entry = Get-ChildItem 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall', 'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall' -ErrorAction SilentlyContinue |
        Get-ItemProperty -ErrorAction SilentlyContinue |
        Where-Object { $_.DisplayName -like 'PharmaOS*' -and $_.InstallLocation } |
        Select-Object -First 1
    if ($entry) { $InstallDir = $entry.InstallLocation }
}
if (-not $InstallDir) { $InstallDir = Join-Path $env:ProgramFiles 'PharmaOS' }

$ApiExe = Join-Path $InstallDir 'resources\api\pharmaos-api.exe'
$UpgradeScript = Join-Path $InstallDir 'resources\app\upgrade-process.ps1'

Write-Host "=== rehearsal against the installed product (no build, no install) ===" -ForegroundColor Cyan
Write-Caveat 'This does not re-prove the install: no artifact was built, downloaded or installed.'
Write-Caveat 'It runs the rehearsal script from this tree against the build already on this machine.'
if ($CollectFailures) {
    Write-Caveat 'DIAGNOSTIC PASS: steps 5-10 collect failures. The strict run is the gate.'
}
# What this run costs, said before it starts so nobody waits five minutes for a
# step that is not coming. Steps 0-5 establish the state every later step needs and
# take about half a minute on a device that is already provisioned; the expensive
# item in the workflow run is the installer reinstall check inside step 2, which
# only happens when -InstallerSetup is passed and is therefore skipped here.
if (-not $InstallerSetup) {
    Write-Caveat 'Skipping the reinstall check in step 2 (no -InstallerSetup): that check runs the installer over the running product and costs about five and a half minutes.'
}
Write-Caveat 'This run drives the device: it adds a real sale, a return and a drawer session to the installed product''s data.'

if (-not (Test-Path -LiteralPath $ApiExe)) {
    throw "no installed product at $ApiExe. Install PharmaOS first, or pass -InstallDir. This script never installs anything."
}
Write-Host "  install root: $InstallDir"

# The pairing, printed rather than assumed: which script, against which build.
$treeCommit = 'unknown'
$treeDirty = 'unknown'
try {
    $git = Get-Command git -ErrorAction SilentlyContinue
    if ($git) {
        $treeCommit = (& $git.Source -C $RepoRoot rev-parse --short HEAD 2>$null)
        $dirty = (& $git.Source -C $RepoRoot status --porcelain 2>$null)
        $treeDirty = if ($dirty) { 'dirty' } else { 'clean' }
    }
}
catch { $treeCommit = 'unknown' }
$buildInfo = Join-Path $InstallDir 'resources\build-info.json'
if (Test-Path -LiteralPath $buildInfo) {
    try {
        $stamp = Get-Content -LiteralPath $buildInfo -Raw | ConvertFrom-Json
        Write-Host "  installed product was built from: $($stamp.commit) ($($stamp.dirty), $($stamp.built_at))"
        if ("$($stamp.commit)".Trim() -ne "$treeCommit".Trim()) {
            Write-Caveat 'The installed product was NOT built from this tree: the run tests this tree''s script against an older product.'
        }
    }
    catch { Write-Caveat "could not read $buildInfo : $($_.Exception.Message)" }
}
else {
    Write-Caveat 'The installed product carries no build-info.json, so its commit is unknown: it predates commit stamping.'
}
$buildHash = (Get-FileHash -LiteralPath $ApiExe -Algorithm SHA256).Hash.Substring(0, 16)
$buildVersion = try { (Get-Item -LiteralPath $ApiExe).VersionInfo.FileVersion } catch { '' }
Write-Host "  rehearsal script: $Rehearsal (tree $treeCommit, $treeDirty)"
Write-Host "  installed build:  pharmaos-api.exe $buildVersion sha256:$buildHash"
if ($treeDirty -eq 'dirty') {
    Write-Caveat 'The tree is dirty: the script under test is not the committed one. Fine for iterating, not evidence.'
}

# ------------------------------------------------------------------- the guard
# Named before anything runs, the same way launch-rehearsal.ps1 does it, so a
# missing variable fails in the first second instead of at step 2.
$missing = @()
if (-not $env:PHARMAOS_REHEARSAL_ADMIN_PASSWORD) { $missing += 'PHARMAOS_REHEARSAL_ADMIN_PASSWORD' }
if (-not $env:PHARMAOS_REHEARSAL_LICENSE -and -not $Clean) { $missing += 'PHARMAOS_REHEARSAL_LICENSE (unless the device already carries an active licence)' }
if ($missing) {
    Write-Caveat "not set: $($missing -join ', ')"
    Write-Caveat 'Set them in this shell before running; the rehearsal will refuse them missing anyway.'
}

$arguments = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $Rehearsal, '-InstallRoot', $InstallDir)
if ($CollectFailures) { $arguments += '-CollectFailures' }
if ($Clean) { $arguments += '-Clean' }
if ($InstallerSetup) { $arguments += @('-InstallerSetup', $InstallerSetup) }

# PowerShell 7, by name and refused if absent: Windows PowerShell 5.1 reads the
# rehearsal's Arabic CSV row as ANSI and failed to parse it at line 112. A run in
# the wrong engine must say so here, not fail inside the script as a syntax error.
$Pwsh = (Get-Command pwsh -ErrorAction SilentlyContinue)
if (-not $Pwsh) { throw 'pwsh 7 is not on PATH. The rehearsal script needs it: Windows PowerShell 5.1 mis-parses its Arabic row.' }
Write-Host "  running: pwsh $($arguments -join ' ')" -ForegroundColor Cyan
& $Pwsh.Source @arguments
$code = $LASTEXITCODE
Write-Host "=== the rehearsal exited $code ===" -ForegroundColor $(if ($code -eq 0) { 'Green' } else { 'Red' })
if ($code -eq 0 -and $CollectFailures) {
    Write-Caveat 'Exit 0 in diagnostic mode means no step failed, not that the install works: nothing was installed here.'
}
exit $code
