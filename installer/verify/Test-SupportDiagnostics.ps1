# Run as the ordinary Windows user who exported from the installed desktop app.
# Export on a fresh install (Settings > Support diagnostics); use -ExpectedMode
# startup_failure for the file from the native startup/recovery controls.
param(
    [Parameter(Mandatory)] [string]$ReportPath,
    [Parameter(Mandatory)] [string]$InstallDir,
    [ValidateSet('owner_session', 'startup_failure')] [string]$ExpectedMode = 'owner_session'
)

$ErrorActionPreference = 'Stop'
$file = Get-Item -LiteralPath $ReportPath
$local = [Environment]::GetFolderPath([Environment+SpecialFolder]::LocalApplicationData)
$folder = Join-Path $local 'PharmaOS Diagnostics'
if ($file.DirectoryName -ne $folder -or $file.Name -notmatch '^pharmaos-diagnostics-[a-f0-9]{24}\.json$') {
    throw 'The new export is not in the expected Windows profile directory.'
}
$protected = Get-Acl -LiteralPath $folder
if (-not $protected.AreAccessRulesProtected) { throw 'Diagnostics directory inherits its DACL.' }
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$allowed = @($identity.User.Value, 'S-1-3-4', 'S-1-5-18', 'S-1-5-32-544')
$acl = Get-Acl -LiteralPath $file.FullName
foreach ($secured in @($protected, $acl)) {
    $rules = @($secured.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]))
    $grants = @($rules | Where-Object AccessControlType -eq 'Allow')
    if (-not $grants) { throw 'No access allowed: the rehearsal is not valid.' }
    foreach ($grant in $grants) {
        if ($grant.IdentityReference.Value -notin $allowed) { throw 'Unexpected reader in diagnostics ACL.' }
    }
}
$owner = $acl.GetOwner([Security.Principal.SecurityIdentifier]).Value
if ($owner -ne $identity.User.Value) { throw 'Run the rehearsal as the ordinary user who exported the file.' }

$raw = Get-Content -LiteralPath $file.FullName -Raw -Encoding UTF8
$report = $raw | ConvertFrom-Json
$build = Get-Content -LiteralPath (Join-Path $InstallDir 'resources\build-info.json') -Raw | ConvertFrom-Json
if ($report.format_version -ne 1 -or $report.app.commit -ne $build.commit -or $build.commit -notmatch '^[a-f0-9]{40}$') {
    throw 'Diagnostics did not report the installed build stamp.'
}
$required = @('format_version', 'context', 'file_access', 'app', 'schema', 'logs', 'integrity',
    'failed_jobs', 'printer', 'windows', 'disk', 'e_receipts', 'blind_spots')
$fields = @($report.PSObject.Properties.Name)
if ((Compare-Object $required $fields) -or $fields[-1] -ne 'blind_spots') { throw 'Report sections are incomplete.' }
if ($report.context.mode -ne $ExpectedMode -or $report.windows.status -ne 'ok' -or $report.disk.status -ne 'ok') {
    throw 'Report mode or local Windows/disk data is not as expected.'
}
if ($ExpectedMode -eq 'startup_failure') {
    if ($report.context.notice -notmatch 'without verified database readiness or app login') { throw 'Unverified startup warning missing.' }
    foreach ($section in @($report.failed_jobs, $report.e_receipts)) {
        if ($section.reason -ne 'no_verified_app_login' -or 'entries' -in $section.PSObject.Properties.Name) {
            throw 'An unverified startup report did not exclude customer-linked rows.'
        }
    }
}
else {
    if ($report.schema.status -ne 'ok' -or $report.failed_jobs.status -ne 'ok' -or $report.e_receipts.status -ne 'ok') {
        throw 'Expected the complete applied schema and queryable job/receipt stores on a clean install.'
    }
    if ($report.failed_jobs.row_count -ne 0 -or $report.e_receipts.row_count -ne 0) {
        throw 'The installed rehearsal must run before sample jobs or receipts are added.'
    }
}
# ${ExpectedMode}, NOT $ExpectedMode: - a colon right after a variable name inside a double-quoted string is a
# SCOPE separator to PowerShell's tokenizer, and `$ExpectedMode: ` is "Variable reference is not valid. ':' was
# not followed by a valid variable name character". Measured 25 Dec 2026 by the new PowerShell parse step on its
# first execution: 41 files parsed, this one with a syntax error - which means this verification script has
# never run, on any machine, since the day it was written. The braces delimit the name.
Write-Host "PASS diagnostics ${ExpectedMode}: file parsed, local ACL scoped, installed commit matches."
