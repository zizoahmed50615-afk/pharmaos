<#
.SYNOPSIS
What of the suite's pins is already on this machine? Local files only, no network.

.DESCRIPTION
The wheel-coverage step asked this and died on a 401 from the GitHub API before it
looked at anything: it fetched requirements.lock over REST. This probe carries the
pins inline (generated from apps/api/requirements.lock and tools/qa-env.ps1), so the
job needs no checkout, no token, no action and no install. Its transfer is the script.

It answers three separate questions and never merges them into one number:
  installed            the QA venv holds that distribution at the pinned version
  recoverable          pip's http cache holds a wheel body for it, and that wheel's
                       own .dist-info/WHEEL declares a tag this interpreter and
                       platform can install (a manylinux wheel is not recoverable
                       here, and counting it would overstate coverage)
  missing              neither of the above

It exits 0 whatever it finds: a probe that fails when coverage is low cannot be read
on a machine where coverage is low.
#>
param(
    [string]$QaHome = '',
    [string]$Venv = '',
    [string[]]$CacheRoots = @(),
    [string]$PnpmStore = '',
    [string[]]$WebPackages = @()
)
$ErrorActionPreference = 'Stop'

# tools/qa-env.ps1 keeps everything outside the checkout under this one root:
#   wheelhouse\  pip-cache\  venvs\<dependency-hash>\
# The pip cache the suite uses is that pip-cache, not pip's default one, so both
# are scanned and each is named in the output.
if (-not $QaHome) { $QaHome = if ($env:PHARMAOS_QA_HOME) { $env:PHARMAOS_QA_HOME } elseif ($env:LOCALAPPDATA) { Join-Path $env:LOCALAPPDATA 'pharmaos-qa' } else { Join-Path $env:USERPROFILE 'pharmaos-qa' } }
if (-not $Venv) {
    $venvsRoot = Join-Path $QaHome 'venvs'
    if (Test-Path -LiteralPath $venvsRoot) {
        $keys = @(Get-ChildItem -LiteralPath $venvsRoot -Directory -ErrorAction SilentlyContinue)
        Write-Host ("qa home: {0}; venv keys present: {1} ({2})" -f $QaHome, $keys.Count, (($keys | ForEach-Object { $_.Name }) -join ', '))
        $Venv = $venvsRoot
    } else { $Venv = '' }
}

# generated from apps/api/requirements.lock and tools/qa-env.ps1 Get-QaDevPins
# 47 pins
$pins = [ordered]@{
    'annotated-doc' = '0.0.7'
    'annotated-types' = '0.8.0'
    'anyio' = '4.16.0'
    'argon2-cffi' = '25.1.0'
    'argon2-cffi-bindings' = '26.2.0'
    'asyncpg' = '0.31.0'
    'black' = '26.10.1'
    'certifi' = '2026.11.20'
    'cffi' = '2.1.1'
    'click' = '8.5.1'
    'cryptography' = '49.0.0'
    'et-xmlfile' = '2.0.0'
    'fastapi' = '0.139.0'
    'greenlet' = '3.5.6'
    'h11' = '0.16.0'
    'httpcore' = '1.0.9'
    'httptools' = '0.9.0'
    'httpx' = '0.28.1'
    'idna' = '3.22'
    'jaraco-classes' = '3.4.0'
    'jaraco-context' = '6.1.2'
    'jaraco-functools' = '4.6.0'
    'keyring' = '25.7.0'
    'more-itertools' = '11.2.1'
    'mypy' = '2.2.0'
    'openpyxl' = '3.1.5'
    'pip' = 'any'
    'pydantic' = '2.13.4'
    'pydantic-core' = '2.46.4'
    'pydantic-settings' = '2.14.2'
    'pyjwt' = '2.15.0'
    'pytest' = '9.1.1'
    'pytest-asyncio' = '1.4.0'
    'python-dotenv' = '1.2.4'
    'python-multipart' = '0.0.31'
    'pyyaml' = '6.0.4'
    'ruff' = '0.15.21'
    'setuptools' = 'any'
    'sqlalchemy' = '2.0.51'
    'starlette' = '1.10.0'
    'types-psycopg2' = '2.9.21.20261206'
    'typing-extensions' = '4.16.0'
    'typing-inspection' = '0.4.5'
    'uvicorn' = '0.51.0'
    'watchfiles' = '1.3.0'
    'websockets' = '17.4'
    'wheel' = 'any'
}
Write-Host ("pins to cover: {0}" -f $pins.Count)

$PythonTag = 'cp312'
$PlatformTag = 'win_amd64'

function Test-TagCompatible([string]$tag) {
    # tag is python-abi-platform, e.g. cp312-cp312-win_amd64, py3-none-any, cp39-abi3-win_amd64
    $parts = $tag.ToLowerInvariant().Split('-')
    if ($parts.Count -lt 3) { return $false }
    $py = $parts[0]; $abi = $parts[1]; $plat = $parts[2]
    if ($plat -ne $PlatformTag -and $plat -ne 'any') { return $false }
    if ($py -eq $PythonTag -or $py -eq 'py3') { return $true }
    if ($abi -eq 'abi3' -and $py -match '^cp3(\d+)$' -and [int]$Matches[1] -le 12) { return $true }
    return $false
}

# ---- 1. the venv, by .dist-info/METADATA (name and version, not the folder name)
$installed = @{}
if ($Venv -and (Test-Path -LiteralPath $Venv)) {
    $sites = @(Get-ChildItem -LiteralPath $Venv -Directory -Recurse -Filter 'site-packages' -ErrorAction SilentlyContinue)
    foreach ($site in $sites) {
        foreach ($info in (Get-ChildItem -LiteralPath $site.FullName -Directory -Filter '*.dist-info' -ErrorAction SilentlyContinue)) {
            $meta = Join-Path $info.FullName 'METADATA'
            if (-not (Test-Path -LiteralPath $meta)) { continue }
            $name = $null; $version = $null
            foreach ($line in (Get-Content -LiteralPath $meta -TotalCount 40)) {
                if (-not $name -and $line -match '^Name:\s*(.+)$') { $name = $Matches[1].Trim().ToLowerInvariant().Replace('_', '-') }
                elseif (-not $version -and $line -match '^Version:\s*(.+)$') { $version = $Matches[1].Trim() }
            }
            if ($name) { $installed[$name] = $version }
        }
    }
    Write-Host ("venv: {0}; distributions found: {1}" -f $Venv, $installed.Count)
} else {
    Write-Host ("venv: none at '{0}' - skipped" -f $Venv)
}

# ---- 2. pip's http cache, by wheel body, with the wheel's own tag check
if (-not $CacheRoots -or $CacheRoots.Count -eq 0) {
    # Each base is checked before Join-Path: on a machine where one of these is
    # unset, Join-Path throws and the probe would die before scanning anything.
    # A separate list: $CacheRoots is a typed [string[]] parameter, so assigning a
    # List to it coerces back to a fixed-size array and .Add() then throws.
    $roots = New-Object System.Collections.Generic.List[string]
    $roots.Add((Join-Path $QaHome 'pip-cache'))
    foreach ($base in @($env:LOCALAPPDATA, $env:APPDATA, $env:USERPROFILE)) {
        if (-not $base) { continue }
        $roots.Add((Join-Path $base 'pip\Cache'))
        $roots.Add((Join-Path $base 'AppData\Local\pip\Cache'))
    }
    $CacheRoots = @($roots | Select-Object -Unique)
}
Add-Type -AssemblyName System.IO.Compression.FileSystem
$recoverable = @{}
$incompatible = 0
$bodies = 0
foreach ($root in $CacheRoots) {
    if (-not (Test-Path -LiteralPath $root)) { Write-Host ("cache: {0} does not exist" -f $root); continue }
    $files = @(Get-ChildItem -LiteralPath $root -File -Recurse -ErrorAction SilentlyContinue)
    Write-Host ("cache: {0} holds {1} file(s), {2} MB" -f $root, $files.Count, [math]::Round((($files | Measure-Object -Property Length -Sum).Sum) / 1MB, 1))
    foreach ($file in $files) {
        if ($file.Length -lt 512) { continue }
        $bodies++
        try {
            $zip = [System.IO.Compression.ZipFile]::OpenRead($file.FullName)
            try {
                $metaEntry = $zip.Entries | Where-Object { $_.FullName -match '^(?<d>[^/]+\.dist-info)/METADATA$' } | Select-Object -First 1
                if (-not $metaEntry) { continue }
                $distInfo = $metaEntry.FullName.Split('/')[0]
                $wheelEntry = $zip.Entries | Where-Object { $_.FullName -eq "$distInfo/WHEEL" } | Select-Object -First 1
                $tags = @()
                if ($wheelEntry) {
                    $reader = New-Object System.IO.StreamReader($wheelEntry.Open())
                    try { $tags = @($reader.ReadToEnd().Split("`n") | Where-Object { $_ -match '^Tag:\s*(.+)$' } | ForEach-Object { $Matches[1].Trim() }) }
                    finally { $reader.Dispose() }
                }
                if (-not ($tags | Where-Object { Test-TagCompatible $_ })) { $incompatible++; continue }
                $reader = New-Object System.IO.StreamReader($metaEntry.Open())
                try {
                    $text = $reader.ReadToEnd()
                } finally { $reader.Dispose() }
                $name = $null; $version = $null
                foreach ($line in $text.Split("`n")) {
                    if (-not $name -and $line -match '^Name:\s*(.+)$') { $name = $Matches[1].Trim().ToLowerInvariant().Replace('_', '-') }
                    elseif (-not $version -and $line -match '^Version:\s*(.+)$') { $version = $Matches[1].Trim() }
                    if ($name -and $version) { break }
                }
                if ($name) { $recoverable[$name] = $version }
            } finally { $zip.Dispose() }
        } catch { }
    }
}
Write-Host ("cache bodies examined: {0}; recoverable wheels: {1}; skipped as incompatible with {2}-{3}: {4}" -f $bodies, $recoverable.Count, $PythonTag, $PlatformTag, $incompatible)

# ---- 3. the three buckets, printed whether or not anything is missing ----------
$isInstalled = New-Object System.Collections.Generic.List[string]
$isRecoverable = New-Object System.Collections.Generic.List[string]
$isMissing = New-Object System.Collections.Generic.List[string]
foreach ($name in ($pins.Keys | Sort-Object)) {
    $pin = $pins[$name]
    $ok = $false
    if ($installed.ContainsKey($name)) {
        if ($pin -eq 'any' -or $installed[$name] -eq $pin) { $isInstalled.Add($name); $ok = $true }
        else { $isMissing.Add("$name (venv has $($installed[$name]), pin $pin)"); continue }
    }
    if ($recoverable.ContainsKey($name)) {
        if ($pin -eq 'any' -or $recoverable[$name] -eq $pin) { if (-not $ok) { $isRecoverable.Add($name) }; continue }
        if (-not $ok) { $isMissing.Add("$name (cache has $($recoverable[$name]), pin $pin)") }
        continue
    }
    if (-not $ok) { $isMissing.Add($name) }
}
Write-Host ("COVERAGE installed: {0} of {1}" -f $isInstalled.Count, $pins.Count)
Write-Host ("COVERAGE recoverable-and-compatible: {0} of {1}" -f $isRecoverable.Count, $pins.Count)
Write-Host ("COVERAGE missing: {0} of {1}" -f $isMissing.Count, $pins.Count)
Write-Host ("installed: {0}" -f ($isInstalled -join ', '))
Write-Host ("recoverable: {0}" -f ($isRecoverable -join ', '))
Write-Host ("missing: {0}" -f ($isMissing -join '; '))

# ---- 4. the pnpm store, read-only, only when asked ----------------------------
if ($PnpmStore -and $WebPackages.Count -gt 0) {
    if (-not (Test-Path -LiteralPath $PnpmStore)) { Write-Host ("pnpm store: none at '{0}'" -f $PnpmStore) }
    else {
        $watch = [System.Diagnostics.Stopwatch]::StartNew()
        $index = Join-Path $PnpmStore 'index'
        $found = New-Object System.Collections.Generic.HashSet[string]
        if (Test-Path -LiteralPath $index) {
            foreach ($f in (Get-ChildItem -LiteralPath $index -File -Recurse -Filter '*.json' -ErrorAction SilentlyContinue)) {
                foreach ($pkg in $WebPackages) {
                    if ($f.Name -like "*-$pkg.json" -or $f.Name -like "*-$($pkg.Replace('/','+')).json") { [void]$found.Add($pkg) }
                }
            }
        }
        $watch.Stop()
        Write-Host ("pnpm store: {0} of {1} web packages present, scanned in {2}s (read-only)" -f $found.Count, $WebPackages.Count, [math]::Round($watch.Elapsed.TotalSeconds,1))
    }
}
Write-Host ("probe transfer: 0 dependency bytes (local files only)")
exit 0
