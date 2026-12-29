# installer/build-installer.ps1 - M6: ONE command builds the offline installer.
#
# Pipeline (every stage has its own gate; stop on first failure):
#   1. fetch-binaries.ps1   - pinned PG 17.11 (EDB) + Node 22.23.3 + manifest
#   2. check-vcredist.ps1   - empirical VC++ verdict (currently: none)
#   3. build-api.ps1        - PyInstaller onedir of the FastAPI API
#   4. build-web.ps1        - Next standalone + bundled node.exe
#   5. electron-builder     - NSIS per-machine installer (extraResources carry
#                             api/web/pg + PS helpers)
#
# Output: installer\dist\installer\PharmaOS-Setup-<version>.exe (~522MB)
#
# Usage:  powershell -ExecutionPolicy Bypass -File installer\build-installer.ps1
#         (run from an ELEVATED shell is NOT required; the first-run wizard
#          on the device handles everything user-scoped)

param(
    # Build an artifact with no vendor trust set on purpose. The EXE will refuse to start in a
    # production process; it exists for rehearsals of everything before activation.
    [switch]$AllowNoVendorKey
)
$ErrorActionPreference = "Continue"
$RepoRoot = (Resolve-Path "$PSScriptRoot\..").Path
$PythonExe = if ($env:PHARMAOS_PYTHON) { $env:PHARMAOS_PYTHON } else { "python" }
$steps = @(
    "fetch-binaries.ps1",
    "check-vcredist.ps1",
    "build-api.ps1",
    "build-web.ps1"
)

foreach ($step in $steps) {
    Write-Host ""
    Write-Host "==== $step ====" -ForegroundColor Cyan
    & powershell -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot $step)
    if ($LASTEXITCODE -ne 0) { throw "$step failed with $LASTEXITCODE" }
}

# No DDI dataset is bundled. There is no source we may redistribute inside a paid
# product: the free-source extraction cannot be shipped, DDInter is non-commercial,
# and the pharmacist-reviewed set does not exist yet. The runtime therefore ships
# empty, with a manifest that says so, and the interaction check reports that it has
# no data instead of quietly finding nothing. Do not "fix" a build by copying a
# dataset back in: that is the licensing problem this decision avoids.
$DdiDestination = Join-Path $RepoRoot "installer\dist\ddi"
Write-Host "==== stage an empty DDI runtime ====" -ForegroundColor Cyan
if (Test-Path $DdiDestination) { Remove-Item -Recurse -Force $DdiDestination }
New-Item -ItemType Directory -Force -Path $DdiDestination | Out-Null
$DdiManifestPath = Join-Path $DdiDestination "manifest.json"
$DdiManifestJson = [ordered]@{
    dataset_version          = "none"
    dataset_id               = "not-bundled"
    release_status           = "NOT_BUNDLED"
    clinical_approval_required = $true
    pharmacist_reviewer_id   = $null
    not_bundled_reason       = "No DDI dataset may be redistributed in this build: the free-source extraction is not licensed for it, DDInter is non-commercial, and the pharmacist-reviewed set does not exist yet. The interaction check reports that it has no data."
}
# Written through .NET, not Set-Content: under Windows PowerShell 5.1
# `Set-Content -Encoding UTF8` prefixes a byte-order mark, the product's JSON reader
# refused it, and run 49296640735 answered 500 "Unexpected error." to the first sale
# of a fresh install. UTF8Encoding($false) writes UTF-8 with no BOM in every edition.
$DdiManifestText = ($DdiManifestJson | ConvertTo-Json -Depth 4) + "`n"
[System.IO.File]::WriteAllText($DdiManifestPath, $DdiManifestText, (New-Object System.Text.UTF8Encoding($false)))
if (-not (Test-Path $DdiManifestPath)) { throw "failed to write the DDI runtime manifest" }

# Which source built this artifact, stamped where the product can be asked. The
# local rehearsal (installer/rehearse-installed.ps1) reports it, so a run against a
# stale install says so instead of quietly testing an older product.
$BuildCommit = "unknown"
$BuildDirty = "unknown"
try {
    $BuildCommit = (& git -C $RepoRoot rev-parse HEAD 2>$null)
    $dirty = (& git -C $RepoRoot status --porcelain 2>$null)
    $BuildDirty = if ($dirty) { "dirty" } else { "clean" }
}
catch { Write-Host "could not read the source commit: $($_.Exception.Message)" -ForegroundColor Yellow }
$BuildInfo = [ordered]@{
    commit   = "$BuildCommit".Trim()
    dirty    = "$BuildDirty".Trim()
    built_at = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
}
$BuildInfoPath = Join-Path $RepoRoot "installer\dist\build-info.json"
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $BuildInfoPath) | Out-Null
[System.IO.File]::WriteAllText($BuildInfoPath, (($BuildInfo | ConvertTo-Json) + "`n"), (New-Object System.Text.UTF8Encoding($false)))
Write-Host ("build-info: commit={0} dirty={1} built_at={2}" -f $BuildInfo.commit, $BuildInfo.dirty, $BuildInfo.built_at)

Write-Host ""
Write-Host "==== electron-builder (NSIS) ====" -ForegroundColor Cyan
Push-Location (Join-Path $RepoRoot "apps\desktop")
& pnpm build
if ($LASTEXITCODE -ne 0) { Pop-Location; throw "desktop build failed with $LASTEXITCODE" }
& npx electron-builder --win nsis
$Rc = $LASTEXITCODE
Pop-Location
if ($Rc -ne 0) { throw "electron-builder failed with $Rc" }

$setup = Get-ChildItem (Join-Path $RepoRoot "installer\dist\installer") -Filter "PharmaOS-Setup-*.exe" |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
if (-not $setup) { throw "installer exe missing after the build" }

# Packaging gate: verify the shipped runtime, not only the source/vendor tree.
# This catches an over-aggressive PostgreSQL filter before the EXE reaches a VM.
$Unpacked = Join-Path $RepoRoot "installer\dist\installer\win-unpacked"
$PgBin = Join-Path $Unpacked "resources\pg\bin"
$DdiRoot = Join-Path $Unpacked "resources\ddi"
$DdiManifestPath = Join-Path $DdiRoot "manifest.json"
if (-not (Test-Path -LiteralPath $DdiManifestPath)) {
    throw "the packaged app has no DDI runtime manifest: the interaction check would have no way to say it has no data"
}
$DdiManifest = Get-Content (Join-Path $DdiRoot "manifest.json") -Raw | ConvertFrom-Json
if (-not $DdiManifest.dataset_version) {
    throw "DDI manifest is missing dataset_version"
}
# Production gate: clinical release must be CLINICALLY_APPROVED.
# Development/testable builds are allowed; CI rejects unsigned production releases.
if ($DdiManifest.release_status -eq "CLINICALLY_APPROVED" -and
    $DdiManifest.clinical_approval_required -eq $true -and
    -not $DdiManifest.pharmacist_reviewer_id) {
    throw "CLINICALLY_APPROVED dataset missing pharmacist_reviewer_id: $($DdiManifest.dataset_version)"
}
Write-Host "DDI dataset gate: version=$($DdiManifest.dataset_version) status=$($DdiManifest.release_status)" -ForegroundColor Cyan

# THE VENDOR TRUST SET IS A BUILD-TIME FACT, NOT A STARTUP SURPRISE.
# Run 51058650293 shipped an installer whose API refused to start ninety seconds into a pharmacy's
# first launch: "the vendor trust set carries 0 key(s) (none) in a production process"
# (pharmaos_api/licensing/vendor_key.py:99). The product's own guard was right; the discovery point
# was wrong. A build with no vendor key produces an artifact that cannot start, so it is refused
# HERE, before an EXE exists, unless the caller says out loud that they are building a marked
# non-production artifact.
#
# The probe runs the product's own module rather than grepping this tree for identifiers: a regex
# over vendor_key.py would go green the day the constant moves, which is the defect a check coupled
# to a location always has. If the probe cannot run at all, this FAILS - a check that cannot run is
# not a check that passed.
if (-not $AllowNoVendorKey) {
    Write-Host "==== vendor trust set gate ====" -ForegroundColor Cyan
    $probe = @'
import sys
sys.path.insert(0, "apps/api/src")
from pharmaos_api.licensing.vendor_key import VENDOR_KID, VENDOR_LICENSE_PUBLIC_KEYS
live = [k for k, v in VENDOR_LICENSE_PUBLIC_KEYS.items() if v]
print(VENDOR_KID or "<no-kid>")
print(len(live))
'@
    # THE PROBE GOES THROUGH A FILE, NOT THROUGH -c. PowerShell strips the embedded double quotes
    # from an argument handed to a native executable, so `print(VENDOR_KID or "<no-kid>")` reached
    # Python as `print(VENDOR_KID or <no-kid>)` and the build died on a SyntaxError inside the gate
    # that exists to say whether the artifact can start - a gate reporting its own transport as a
    # product defect. Run 51374711339 failed exactly there, at 8afefa38, with the vendor key baked.
    # A file has no quoting to lose, so the probe is written out and read back.
    $probePath = Join-Path ([System.IO.Path]::GetTempPath()) "pharmaos-vendor-probe-$([guid]::NewGuid().ToString('N')).py"
    Set-Content -LiteralPath $probePath -Value $probe -Encoding UTF8
    try {
        $probeOut = & $PythonExe $probePath 2>&1
    } finally {
        Remove-Item -LiteralPath $probePath -Force -ErrorAction SilentlyContinue
    }
    if ($LASTEXITCODE -ne 0) {
        throw "the vendor trust set could not be read at all, so this build cannot say whether it will start: $($probeOut -join ' ')"
    }
    $probeLines = @($probeOut | ForEach-Object { "$_".Trim() } | Where-Object { $_ })
    $vendorKid = $probeLines[0]
    $vendorCount = [int]$probeLines[1]
    if ($vendorCount -lt 1) {
        throw "this artifact carries NO vendor trust set (kid: $vendorKid, keys: $vendorCount) and will not start in production - the API refuses at startup with 'the vendor trust set carries 0 key(s)'. Bake the vendor public key (VENDOR_KID + VENDOR_LICENSE_PUBLIC_KEYS) or pass -AllowNoVendorKey to build a marked non-production artifact."
    }
    Write-Host "vendor trust set gate: kid=$vendorKid, $vendorCount key(s) baked" -ForegroundColor Cyan
}
foreach ($tool in @("postgres.exe", "initdb.exe", "pg_ctl.exe", "pg_dump.exe", "pg_restore.exe", "psql.exe", "pg_isready.exe")) {
    if (-not (Test-Path (Join-Path $PgBin $tool))) { throw "required PostgreSQL runtime missing from package: $tool" }
}
$ForbiddenPg = @(
    (Join-Path $PgBin "stackbuilder.exe"),
    (Join-Path $PgBin "wxmsw3211u_core_vc_x64_custom.dll"),
    (Join-Path $Unpacked "resources\pg\lib\pgxs")
)
foreach ($path in $ForbiddenPg) {
    if (Test-Path $path) { throw "development PostgreSQL artifact was packaged: $path" }
}
$StaticPgArtifacts = Get-ChildItem (Join-Path $Unpacked "resources\pg\lib") -Recurse -File -ErrorAction SilentlyContinue |
    Where-Object { $_.Extension -in @('.a', '.lib') }
if ($StaticPgArtifacts) { throw "static PostgreSQL development artifacts were packaged" }
$LocaleNames = @(Get-ChildItem (Join-Path $Unpacked "locales") -File -ErrorAction SilentlyContinue | Select-Object -ExpandProperty BaseName)
if (@($LocaleNames | Sort-Object) -join ',' -ne 'ar,en-US') {
    throw "unexpected Electron locales packaged: $($LocaleNames -join ',')"
}
Write-Host "packaging runtime gate passed: PostgreSQL + DDI dataset + Electron locales verified" -ForegroundColor Green

# ---- Wave 1 §4: code-signing gate ------------------------------------------
# A release build must ship a VALID Authenticode signature. Signing itself is
# electron-builder's job (CSC_LINK + CSC_KEY_PASSWORD, or a certificate in the
# store with PHARMAOS_SIGNING_SUBJECT); this gate refuses to call an unsigned
# EXE a release. Test builds (PHARMAOS_RELEASE != 1) still build and still get
# the signature REPORTED, so the SmartScreen problem stays visible.
Write-Host ""
Write-Host "==== verify Authenticode signature ====" -ForegroundColor Cyan
& powershell -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "verify-signature.ps1") -Path $setup.FullName
$SignatureRc = $LASTEXITCODE
if ($env:PHARMAOS_RELEASE -eq "1" -and $SignatureRc -ne 0) {
    throw "release build is not validly signed (verify-signature.ps1 exit $SignatureRc). Provide CSC_LINK/CSC_KEY_PASSWORD (or PHARMAOS_SIGNING_SUBJECT) and rebuild."
}
if ($SignatureRc -ne 0) {
    Write-Host "WARNING: unsigned build - SmartScreen will warn users. Allowed only because PHARMAOS_RELEASE != 1." -ForegroundColor Yellow
}

# The manifest travels with the build so M6-1 can prove tested == shipped.
Write-Host ""
Write-Host "================================================" -ForegroundColor Green
Write-Host "OFFLINE INSTALLER READY:" -ForegroundColor Green
Write-Host $setup.FullName
Write-Host ("size: {0:N0} bytes" -f $setup.Length)
Write-Host "================================================" -ForegroundColor Green
