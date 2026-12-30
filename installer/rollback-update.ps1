# installer/rollback-update.ps1 - Wave 1 §4: put a device back on the previous
# version, with its data, after a bad upgrade.
#
# The pre-upgrade backup is the rollback point: the API takes it at first boot
# of a new version, BEFORE any migration runs, and records the receipt in
#   %ProgramData%\PharmaOS\backups\upgrade_state.json
#
# Default is a DRY RUN: it prints exactly what it would do. Add -Execute to act.
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File rollback-update.ps1
#   powershell -ExecutionPolicy Bypass -File rollback-update.ps1 -Execute
#   powershell -ExecutionPolicy Bypass -File rollback-update.ps1 -Execute -Installer "D:\PharmaOS-Setup-1.1.0.exe"
param(
    [switch]$Execute,
    [string]$Installer,
    [string]$BackupFile,
    # F-07b: the signed manifest for -Installer. Defaults to
    # "<installer>.manifest.json" next to the package.
    [string]$Manifest
)

$ErrorActionPreference = 'Stop'
$data = Join-Path $env:PROGRAMDATA 'PharmaOS'
$install = Join-Path $env:PROGRAMFILES 'PharmaOS'
$backups = Join-Path $data 'backups'
$pgData = Join-Path $data 'pgdata'
$apiExe = Join-Path $install 'resources\api\pharmaos-api.exe'
$pgCtl = Join-Path $install 'resources\pg\bin\pg_ctl.exe'
$stateFile = Join-Path $backups 'upgrade_state.json'

Write-Host '== PharmaOS update rollback =='
Write-Host "data root : $data"
Write-Host "install   : $install"

if (-not $BackupFile) {
    if (-not (Test-Path -LiteralPath $stateFile)) {
        Write-Error "no upgrade receipt at $stateFile - this device has no recorded pre-upgrade backup. Restore a backup manually (backup restore --file) before reinstalling an older version."
        exit 2
    }
    $state = Get-Content -LiteralPath $stateFile -Raw | ConvertFrom-Json
    if (-not $state.backup_file) {
        Write-Error "the upgrade receipt has no backup_file; nothing to roll back to."
        exit 2
    }
    $BackupFile = Join-Path $backups $state.backup_file
    Write-Host "receipt   : from schema $($state.from_schema) -> $($state.to_schema) at $($state.created_at)"
}

if (-not (Test-Path -LiteralPath $BackupFile)) {
    Write-Error "backup file not found: $BackupFile"
    exit 2
}

# F-07b: a rollback is still an update, and an update we cannot prove came from
# the vendor is refused, not warned about. Checked BEFORE anything is stopped, so
# a package that fails verification leaves the running system untouched.
if ($Installer) {
    $manifestPath = if ($Manifest) { $Manifest } else { "${Installer}.manifest.json" }
    if (-not (Test-Path -LiteralPath $manifestPath)) {
        Write-Error "no signed manifest for $Installer (looked for $manifestPath). An update that cannot be verified is refused: re-download the package with its manifest, or restore from the backup alone by re-running without -Installer."
        exit 6
    }
    if (-not (Test-Path -LiteralPath $apiExe)) {
        Write-Error "API executable missing at $apiExe - cannot verify the package signature. Reinstall the previous version, then re-run with -BackupFile only."
        exit 6
    }
    Write-Host ''
    Write-Host "verifying the package signature ($manifestPath)"
    & $apiExe update verify --manifest $manifestPath --package-dir (Split-Path -Parent $Installer)
    if ($LASTEXITCODE -ne 0) {
        Write-Error "the package signature did not verify (update verify exit $LASTEXITCODE). Refused: nothing was stopped and no data was restored."
        exit 6
    }
}

Write-Host ''
Write-Host 'plan:'
Write-Host '  1. stop the app and PostgreSQL'
Write-Host "  2. restore $BackupFile into the live cluster (staged + verified, pgdata.previous kept)"
if ($Installer) {
    Write-Host "  3. reinstall the previous version from $Installer (signature verified)"
} else {
    Write-Host '  3. reinstall the previous version (pass -Installer <setup.exe> to do it here)'
}
Write-Host '  4. start PharmaOS and confirm /api/v1/health/ready reports the old schema'

if (-not $Execute) {
    Write-Host ''
    Write-Host 'dry run - nothing was changed. Re-run with -Execute to perform it.'
    exit 0
}

Write-Host ''
Write-Host '== executing =='
Stop-Process -Name PharmaOS -Force -ErrorAction SilentlyContinue
Stop-Process -Name pharmaos-api -Force -ErrorAction SilentlyContinue
Stop-Process -Name node -Force -ErrorAction SilentlyContinue
if ((Test-Path -LiteralPath $pgCtl) -and (Test-Path (Join-Path $pgData 'postmaster.pid'))) {
    & $pgCtl -D $pgData stop -m fast
}

if (-not (Test-Path -LiteralPath $apiExe)) {
    Write-Error "API executable missing at $apiExe - reinstall the previous version first, then re-run with -BackupFile."
    exit 3
}

# The API restores at cluster level: a staging cluster is built and verified
# before the live one is swapped, and pgdata.previous is kept as the way back.
& $apiExe backup restore --file $BackupFile --pgdata $pgData
if ($LASTEXITCODE -ne 0) {
    Write-Error "restore failed with exit code $LASTEXITCODE - the live cluster was not replaced."
    exit 4
}

if ($Installer) {
    if (-not (Test-Path -LiteralPath $Installer)) {
        Write-Error "installer not found: $Installer"
        exit 5
    }
    # -PassThru + WaitForExit, NOT -Wait: on Windows -Wait waits for the process TREE, and the
    # installer starts the product, so the call would not return while the app it just reinstalled is
    # running. This is the rollback path - it runs when an upgrade has already gone wrong.
    $rollback = Start-Process -FilePath $Installer -PassThru
    if (-not $rollback.WaitForExit(900000)) {
        Write-Error "the installer did not exit within 15 minutes"
        exit 6
    }
    if ($rollback.ExitCode -ne 0) { Write-Error "the installer exited $($rollback.ExitCode)" ; exit 7 }
}

Write-Host ''
Write-Host 'rollback finished. Start PharmaOS; the health screen must show the previous schema version and a green backup.'
exit 0
