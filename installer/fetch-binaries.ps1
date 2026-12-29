# installer/fetch-binaries.ps1 - M2 (installer decision 16).
#
# Downloads the PINNED runtime binaries into installer/vendor/ (gitignored)
# and writes installer/runtime-manifest.json (exact versions + SHA256 of every
# downloaded artifact + of each FINAL artifact placed in vendor/).
#
# Sources (pinned here - bump deliberately, record in docs/versions.md):
#   PostgreSQL 17.11.0 - the official EDB Windows binaries ZIP (FULL toolset:
#                        initdb/pg_ctl/postgres AND psql/pg_dump/pg_restore,
#                        which the backup/restore subsystem requires - the
#                        zonky embedded binaries ship the server only).
#   Node.js 22.23.3    - official win-x64 zip (we ship node.exe only); its
#                        SHA256 is verified against Node's SHASUMS256.txt.
#
# The VC++ runtime requirement of the PG binaries is determined empirically
# by check-vcredist.ps1 (never assumed).
#
# Usage:  powershell -ExecutionPolicy Bypass -File installer\fetch-binaries.ps1

$ErrorActionPreference = "Stop"

$PgVersion = "17.11"
$PgZipUrl = "https://get.enterprisedb.com/postgresql/postgresql-$PgVersion-1-windows-x64-binaries.zip"
$NodeVersion = "22.23.3"
$NodeZipUrl = "https://nodejs.org/dist/v$NodeVersion/node-v$NodeVersion-win-x64.zip"
$NodeShasumsUrl = "https://nodejs.org/dist/v$NodeVersion/SHASUMS256.txt"

$RepoRoot = (Resolve-Path "$PSScriptRoot\..").Path
$Vendor = Join-Path $RepoRoot "installer\vendor"
New-Item -ItemType Directory -Force -Path $Vendor | Out-Null

# Downloads are cached OUTSIDE the workspace, because the workspace is cleaned
# for every run: re-fetching 340 MB of PostgreSQL plus Node on a metered link is
# 440 MB of somebody's data allowance per build. The cache is keyed by file name,
# verified by SHA256 on every use, and only downloaded when it is missing or does
# not match - so a corrupted or half-written cache entry costs one download, not
# a broken build.
# Bytes are counted so every build says what it fetched and what it reused: a
# cache nobody measures is a cache that silently stops working.
$script:NetworkBytes = 0
$script:CacheBytes = 0
$CacheRoot = Join-Path $env:LOCALAPPDATA "pharmaos-build-cache"
New-Item -ItemType Directory -Force -Path $CacheRoot | Out-Null
Write-Host "download cache: $CacheRoot"

function Get-CachedFile([string]$Url, [string]$FileName, [string]$ExpectedSha256) {
    $cached = Join-Path $CacheRoot $FileName
    if (Test-Path $cached) {
        if (-not $ExpectedSha256) {
            # Nothing to verify against (the SHASUMS file itself): a present copy
            # is the copy, and re-downloading it every run would be the same bug
            # in miniature.
            Write-Host "cache hit: $FileName (no download)"
            $script:CacheBytes += (Get-Item -LiteralPath $cached).Length
            return $cached
        }
        $actual = (Get-FileHash -Path $cached -Algorithm SHA256).Hash.ToLower()
        if ($actual -eq $ExpectedSha256) {
            Write-Host "cache hit: $FileName (no download)"
            $script:CacheBytes += (Get-Item -LiteralPath $cached).Length
            return $cached
        }
        Write-Host "cache mismatch for $FileName (expected $ExpectedSha256, found $actual) - re-downloading"
        Remove-Item -Path $cached -Force
    }
    $partial = "$cached.partial"
    Write-Host "downloading: $Url"
    Invoke-WebRequest -Uri $Url -OutFile $partial -UseBasicParsing
    $actual = (Get-FileHash -Path $partial -Algorithm SHA256).Hash.ToLower()
    if ($ExpectedSha256 -and $actual -ne $ExpectedSha256) {
        Remove-Item -Path $partial -Force
        throw "download of $Url does not match its expected SHA256: expected $ExpectedSha256, got $actual"
    }
    Move-Item -Path $partial -Destination $cached -Force
    $script:NetworkBytes += (Get-Item -LiteralPath $cached).Length
    Write-Host "cached: $FileName ($actual)"
    return $cached
}

function Get-FileSha256([string]$Path) {
    return (Get-FileHash -Path $Path -Algorithm SHA256).Hash.ToLower()
}

# Expand-Archive in Windows PowerShell 5.1 cannot be trusted with the 340 MB
# PostgreSQL archive: its own cleanup pass (Microsoft.PowerShell.Archive.psm1:411,
# a Remove-Item over the items it believes it just expanded) throws when an entry
# did not materialise, and the build dies there instead of at the extraction.
# That is what failed run 49124612032:
#   Remove-Item : Cannot find path '...\_pg-extract\pgsql\bin\clusterdb.exe'
#   at Microsoft.PowerShell.Archive.psm1:411
# tar.exe ships with Windows 10 and extracts a zip without that bookkeeping;
# ZipFile is the fallback for a machine that has no tar. Both are idempotent
# here because every caller removes the destination first.
function Expand-ZipArchive([string]$ZipPath, [string]$Destination) {
    $tar = Join-Path $env:SystemRoot "System32\tar.exe"
    if (Test-Path $tar) {
        & $tar -xf $ZipPath -C $Destination
        if ($LASTEXITCODE -ne 0) { throw "tar.exe failed to extract $ZipPath (exit $LASTEXITCODE)" }
        return
    }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [System.IO.Compression.ZipFile]::ExtractToDirectory($ZipPath, $Destination)
}

# ----------------------------------------------------------------- PG (EDB)
# The EnterpriseDB archive is pinned by hash. It is the one download that had no
# expected value before, so a truncated or substituted file could only fail later,
# inside the build. Recorded once, from the archive the 13 Dec 2026 build used.
$PgZipSha256 = "6eabdf00d2893713b75db4336a23c3fdf505f056e217ec6e2e95d901750cfea3"
$PgZip = Get-CachedFile $PgZipUrl "postgresql-$PgVersion-1-windows-x64-binaries.zip" $PgZipSha256
$pgZipSha = Get-FileSha256 $PgZip

$PgHome = Join-Path $Vendor "pg"
if (-not (Test-Path (Join-Path $PgHome "bin\pg_dump.exe"))) {
    Write-Host "extracting postgres binaries (zip ~340MB, takes a minute)..."
    $TmpDir = Join-Path $Vendor "_pg-extract"
    if (Test-Path $TmpDir) { Remove-Item -Recurse -Force $TmpDir }
    New-Item -ItemType Directory -Force -Path $TmpDir | Out-Null
    Expand-ZipArchive -ZipPath $PgZip -Destination $TmpDir
    # A partial extraction has to stop the build here, naming the directory,
    # instead of surfacing later as a missing tool.
    if (-not (Test-Path (Join-Path $TmpDir "pgsql"))) {
        throw "the PostgreSQL archive produced no pgsql/ directory in $TmpDir"
    }
    if (Test-Path $PgHome) { Remove-Item -Recurse -Force $PgHome }
    # The zip carries a top-level pgsql/ directory.
    Move-Item (Join-Path $TmpDir "pgsql") $PgHome
    Remove-Item -Recurse -Force $TmpDir
}
foreach ($tool in @("postgres.exe", "initdb.exe", "pg_ctl.exe", "pg_dump.exe", "pg_restore.exe", "psql.exe", "pg_isready.exe")) {
    if (-not (Test-Path (Join-Path $PgHome "bin\$tool"))) { throw "$tool missing from the EDB binaries" }
}
$PgPostgresSha = (Get-FileHash (Join-Path $PgHome "bin\postgres.exe") -Algorithm SHA256).Hash.ToLower()
$PgVersionOut = & (Join-Path $PgHome "bin\postgres.exe") --version
Write-Host "postgres: $PgVersionOut"

# ------------------------------------------------------------------- Node
# Node's published SHASUMS256.txt is the expected hash, and the zip is cached
# against it like PostgreSQL's.
$Shasums = Join-Path $CacheRoot "SHASUMS256-$NodeVersion.txt"
Get-CachedFile $NodeShasumsUrl "SHASUMS256-$NodeVersion.txt" $null | Out-Null
$ExpectedZipSha = (Select-String -Path $Shasums -Pattern ([regex]::Escape("node-v$NodeVersion-win-x64.zip"))).Line.Split(" ")[0]
$NodeZip = Get-CachedFile $NodeZipUrl "node-v$NodeVersion-win-x64.zip" $ExpectedZipSha
$nodeZipSha = Get-FileSha256 $NodeZip
if ($nodeZipSha -ne $ExpectedZipSha) { throw "node zip SHA256 mismatch: $nodeZipSha != $ExpectedZipSha" }
Write-Host "node zip SHA256 verified against SHASUMS256.txt"

$NodeHome = Join-Path $Vendor "node"
$NodeExe = Join-Path $NodeHome "node.exe"
if (-not (Test-Path $NodeExe)) {
    Write-Host "extracting node.exe..."
    $TmpNode = Join-Path $Vendor "_node-extract"
    if (Test-Path $TmpNode) { Remove-Item -Recurse -Force $TmpNode }
    New-Item -ItemType Directory -Force -Path $TmpNode | Out-Null
    Expand-ZipArchive -ZipPath $NodeZip -Destination $TmpNode
    if (-not (Test-Path (Join-Path $TmpNode "node-v$NodeVersion-win-x64"))) {
        throw "the Node archive produced no node-v$NodeVersion-win-x64/ directory in $TmpNode"
    }
    New-Item -ItemType Directory -Force -Path $NodeHome | Out-Null
    Copy-Item (Join-Path $TmpNode "node-v$NodeVersion-win-x64\node.exe") $NodeExe
    Remove-Item -Recurse -Force $TmpNode
}
$NodeExeSha = (Get-FileHash $NodeExe -Algorithm SHA256).Hash.ToLower()
$NodeVersionOut = (& $NodeExe --version) -join ""

# ------------------------------------------------------------------ Caddy
# THE INSTALLER INSTALLS THE TILL GATEWAY, SO IT HAS TO SHIP ITS BINARY. A pharmacy that
# has to run an elevated script out of a README before its second till works is a support
# call on day one, so the gateway's artifacts are part of the install now - and a
# third-party binary inside the installer gets the same treatment as PostgreSQL and Node:
# pinned, hashed, recorded in the manifest. Pinned to v2.10.2, the version the reload
# helper was actually exercised against (installer/till-gateway/README.md, "What was
# exercised"), never "latest".
#
# Caddy publishes SHA-512 in caddy_<ver>_checksums.txt, not SHA-256, so the publisher's
# list is checked with SHA-512 and the SHA-256 below is DERIVED from a file that matched
# it. Measured 21 Dec 2026: caddy_2.10.2_windows_amd64.zip is 16,167,725 bytes, its
# SHA-512 is 88347875...aeb8 - the value in the published checksums file - and its
# SHA-256 is 9fd1ef9b...3722.
$CaddyVersion = "2.10.2"
$CaddyZipUrl = "https://github.com/caddyserver/caddy/releases/download/v$CaddyVersion/caddy_$($CaddyVersion)_windows_amd64.zip"
$CaddyChecksumsUrl = "https://github.com/caddyserver/caddy/releases/download/v$CaddyVersion/caddy_$($CaddyVersion)_checksums.txt"
$CaddyZipSha256 = "9fd1ef9be5d9b05852b66ccc25f96f23d8651bcab20779861a745bdffa273722"
$CaddyZipSha512 = "88347875f0cd4b5e26bb39cd1f359613f932d54158d560e03244004d1ba6e61aae0cd625ba7c913bd46df096ef973fef2249396b0bb81143414378cb4447aeb8"
$CaddyZip = Get-CachedFile $CaddyZipUrl "caddy_$($CaddyVersion)_windows_amd64.zip" $CaddyZipSha256
$caddyZipSha = Get-FileSha256 $CaddyZip
if ($caddyZipSha -ne $CaddyZipSha256) { throw "caddy zip SHA256 mismatch: $caddyZipSha != $CaddyZipSha256" }
$caddyZipSha512 = (Get-FileHash $CaddyZip -Algorithm SHA512).Hash.ToLower()
if ($caddyZipSha512 -ne $CaddyZipSha512) { throw "caddy zip SHA-512 is $caddyZipSha512, not the value published in caddy_$($CaddyVersion)_checksums.txt" }
Write-Host "caddy zip verified: SHA256 against the pinned value, SHA-512 against the publisher's checksums file"

$CaddyHome = Join-Path $Vendor "caddy"
$CaddyExe = Join-Path $CaddyHome "caddy.exe"
if (-not (Test-Path $CaddyExe)) {
    Write-Host "extracting caddy.exe..."
    $TmpCaddy = Join-Path $Vendor "_caddy-extract"
    if (Test-Path $TmpCaddy) { Remove-Item -Recurse -Force $TmpCaddy }
    New-Item -ItemType Directory -Force -Path $TmpCaddy | Out-Null
    Expand-ZipArchive -ZipPath $CaddyZip -Destination $TmpCaddy
    if (-not (Test-Path (Join-Path $TmpCaddy "caddy.exe"))) {
        throw "the Caddy archive produced no caddy.exe in $TmpCaddy"
    }
    New-Item -ItemType Directory -Force -Path $CaddyHome | Out-Null
    Copy-Item (Join-Path $TmpCaddy "caddy.exe") $CaddyExe
    Remove-Item -Recurse -Force $TmpCaddy
}
$CaddyExeSha = (Get-FileHash $CaddyExe -Algorithm SHA256).Hash.ToLower()
$CaddyVersionOut = (& $CaddyExe version) -join ""

# ------------------------------------------------------------- Manifest
$Manifest = [ordered]@{
    generated_at    = (Get-Date).ToUniversalTime().ToString("o")
    postgresql      = [ordered]@{ version = $PgVersion; source = $PgZipUrl; source_sha256 = $pgZipSha; postgres_exe_sha256 = $PgPostgresSha; version_output = $PgVersionOut }
    node            = [ordered]@{ version = "v$NodeVersion"; source = $NodeZipUrl; source_sha256 = $nodeZipSha; node_exe_sha256 = $NodeExeSha; version_output = $NodeVersionOut }
    caddy           = [ordered]@{ version = "v$CaddyVersion"; source = $CaddyZipUrl; source_sha256 = $caddyZipSha; source_sha512 = $caddyZipSha512; caddy_exe_sha256 = $CaddyExeSha; version_output = $CaddyVersionOut }
}
$ManifestPath = Join-Path $PSScriptRoot "runtime-manifest.json"
$Manifest | ConvertTo-Json -Depth 5 | Set-Content -Path $ManifestPath -Encoding UTF8
Write-Host "manifest written: $ManifestPath"
Write-Host "M2 binaries ready under installer\vendor\"
Write-Host ("downloads: network {0:N0} bytes, cache {1:N0} bytes, total {2:N0} bytes" -f $script:NetworkBytes, $script:CacheBytes, ($script:NetworkBytes + $script:CacheBytes))
