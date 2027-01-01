<#
.SYNOPSIS
The QA virtualenv, kept outside the checkout so a run does not pay for the internet.

.DESCRIPTION
The suite used to create apps/api/.venv-qa inside the checkout on every run and
install the API with its dev extras there. The checkout is cleaned between runs, so
every run downloaded and installed the whole dependency graph again - about two
minutes, and the device that runs this suite is on a metered connection in Egypt.

Three things make a run cost nothing after the machine is primed once:

  1. The venv lives at a stable path outside the checkout, named by a hash of the
     things that decide what goes into it (the dependency declarations of both
     pyproject.toml files, the API's hash-pinned requirements.lock, the Python version
     and the platform). Same hash: reuse it and install nothing. Different hash: a new
     directory, so the old one stays until it is cleaned up and nothing is
     half-upgraded in place. Tool configuration in those files is NOT part of the
     hash: a ruff exemption cannot change a wheel.
  2. PIP_CACHE_DIR points at the runner's disk, so even a rebuild reuses the wheels
     pip already downloaded instead of fetching them again.
  3. Every install runs --no-index --find-links against a local wheelhouse. If a
     wheel is missing there, the install FAILS and says to prime, rather than
     quietly reaching for the network.

Priming (-Prime) is the only mode that touches the network. It fills the wheelhouse
from the hash-pinned lock plus the dev pins; everything after that is offline.

Paths (all outside the checkout):
  %LOCALAPPDATA%\pharmaos-qa\            (Windows)   or  ~/.cache/pharmaos-qa (POSIX)
    wheelhouse\                          every wheel, shared by every key
    pip-cache\                           PIP_CACHE_DIR
    venvs\<hash>\                        one virtualenv per dependency set
#>

function Get-QaHome {
    param([string]$Override = '')
    if ($Override) { return $Override }
    if ($env:PHARMAOS_QA_HOME) { return $env:PHARMAOS_QA_HOME }
    $base = if ($IsWindows) {
        if ($env:LOCALAPPDATA) { $env:LOCALAPPDATA } else { $env:USERPROFILE }
    }
    else {
        if ($env:XDG_CACHE_HOME) { $env:XDG_CACHE_HOME } else { Join-Path $HOME '.cache' }
    }
    return (Join-Path $base 'pharmaos-qa')
}

function Get-QaDependencyDeclarations {
    <#
    The tables in a pyproject.toml that decide what goes into the venv: [project],
    [project.*] and [build-system]. Everything else is a tool's opinion -
    tool.ruff per-file-ignores, tool.black, tool.pytest - and cannot change a wheel.

    Why this is not the whole file any more. Measured 15 Dec 2026: the key hashed the
    whole pyproject.toml, so seven lines of ruff per-file-ignores for the catalogue
    tools (S310 on their urlopen) moved the key from the one this machine had built to
    one it had never seen. The suite then stopped at the toolchain phase with an empty
    wheelhouse, because an ordinary run is --no-index by design. The dependency tables
    were byte-identical across that change: sha256 fc615b9df376cf84c44e8216ed3b3aa7
    over name+text of the three inputs at 8053354, 71f55e5 and 3acba98.
    #>
    param([Parameter(Mandatory)][string]$Path)
    $keep = New-Object System.Collections.Generic.List[string]
    $inside = $false
    foreach ($line in (Get-Content -LiteralPath $Path)) {
        if ($line -match '^\s*\[') {
            $inside = $line -match '^\s*\[(project|build-system)(\.[A-Za-z0-9_-]+)?\]\s*$'
        }
        if ($inside) { $keep.Add($line) }
    }
    return ($keep -join "`n")
}

function Get-QaDependencyInputs {
    # The three inputs, as the text that decides the environment.
    param([Parameter(Mandatory)][string]$RepoRoot)
    $files = @(
        @{ Relative = 'apps/api/pyproject.toml'; Declarations = $true },
        @{ Relative = 'apps/api/requirements.lock'; Declarations = $false },
        # THE DEV SET HAS ITS OWN LOCK, because the runtime lock is runtime-only and the
        # hand-maintained list that used to stand in for it never covered the whole [dev] extra:
        # time-machine was in pyproject and in none of the three sources, and a clean runner
        # failed on it after the wheelhouse had already been filled.
        @{ Relative = 'apps/api/requirements-dev.lock'; Declarations = $false },
        @{ Relative = 'tools/license-cli/pyproject.toml'; Declarations = $true }
    )
    $payload = ''
    foreach ($file in $files) {
        $path = Join-Path $RepoRoot $file.Relative
        if (-not (Test-Path -LiteralPath $path)) { throw "missing dependency input: $path" }
        $text = if ($file.Declarations) {
            Get-QaDependencyDeclarations -Path $path
        }
        else {
            Get-Content -LiteralPath $path -Raw
        }
        $payload += "$(Split-Path -Leaf $path)`n$text"
    }
    return $payload
}

function Get-QaEnvKey {
    # Hash of everything that decides the venv's contents: the dependency
    # declarations of both pyproject.toml files, the API's hash-pinned lock, the
    # Python version and the platform.
    param([Parameter(Mandatory)][string]$RepoRoot, [Parameter(Mandatory)][string]$Python)
    $version = (& $Python --version) -join ' '
    $payload = (Get-QaDependencyInputs -RepoRoot $RepoRoot) +
        "`n$version`n$([System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture)"
    $sha = [System.Security.Cryptography.SHA256]::Create()
    $hash = $sha.ComputeHash([System.Text.Encoding]::UTF8.GetBytes($payload))
    return (-join ($hash | ForEach-Object { $_.ToString('x2') })).Substring(0, 16)
}

function Get-QaDevPins {
    # The pins priming adds on top of the lock: the dev toolchain and the licence
    # CLI's own cryptography and pydantic.
    return @(
        'pytest==9.1.1', 'pytest-asyncio==1.4.0', 'ruff==0.15.21', 'black==26.10.1',
        'mypy==2.2.0', 'types-psycopg2==2.9.21.20261206', 'zxing-cpp==3.2.2', 'numpy==2.5.5',
        'cryptography==49.0.0', 'pydantic==2.13.4'
    )
}

function Test-QaVenvMatchesLock {
    <#
    Does this venv hold the environment the lock describes? Offline, and without
    trusting any marker: every distribution the lock pins must be installed at that
    exact version, every dev pin too, and both projects must be installed.

    This is what makes adopting another key's venv safe instead of a guess. The
    marker cannot answer it - the venv the machine built yesterday was named by the
    old whole-file hash, so its marker says nothing about today's declarations - but
    the installed distributions can, and a different dependency set would show as a
    version mismatch.
    #>
    param(
        [Parameter(Mandatory)][string]$VenvPython,
        [Parameter(Mandatory)][string]$LockPath
    )
    $required = @{}
    $marked = 0
    foreach ($line in (Get-Content -LiteralPath $LockPath)) {
        if ($line -match '^\s*([A-Za-z0-9_.\-]+)\s*==\s*([^\s;\\]+)(.*)$') {
            # A lock line with a platform marker (jeepney is linux-only, pywin32-ctypes
            # is win32-only) is not required on this machine, and requiring it would
            # refuse a correct venv. Skipped, and counted in the reason.
            if ($Matches[3] -match ';') { $marked++; continue }
            $required[$Matches[1].ToLowerInvariant()] = $Matches[2]
        }
    }
    foreach ($pin in (Get-QaDevPins)) {
        if ($pin -match '^([^=]+)==(.+)$') { $required[$Matches[1].ToLowerInvariant()] = $Matches[2] }
    }
    $freeze = & $VenvPython -m pip freeze 2>&1
    if ($LASTEXITCODE -ne 0) { return @{ Ok = $false; Reason = 'pip freeze failed in that venv' } }
    $installed = @{}
    $editable = @{}
    foreach ($line in $freeze) {
        if ($line -match '^([A-Za-z0-9_.\-]+)==([^\s]+)') {
            $installed[$Matches[1].ToLowerInvariant()] = $Matches[2]
        }
        elseif ($line -match '^(?:-e\s+)?([A-Za-z0-9_.\-]+)\s*@\s*(.+)$') {
            $editable[$Matches[1].ToLowerInvariant()] = $Matches[2]
        }
    }
    $missing = New-Object System.Collections.Generic.List[string]
    $wrong = New-Object System.Collections.Generic.List[string]
    foreach ($name in $required.Keys) {
        if (-not $installed.ContainsKey($name)) { $missing.Add($name); continue }
        if ($installed[$name] -ne $required[$name]) {
            $wrong.Add("$name $($installed[$name]) != $($required[$name])")
        }
    }
    if ($missing.Count -gt 0) {
        return @{ Ok = $false; Reason = "missing $($missing.Count) pinned distribution(s): $($missing -join ', ')" }
    }
    if ($wrong.Count -gt 0) {
        return @{ Ok = $false; Reason = "version mismatch: $($wrong -join '; ')" }
    }
    foreach ($project in @('pharmaos-api', 'pharmaos-license-cli')) {
        if (-not $installed.ContainsKey($project) -and -not $editable.ContainsKey($project)) {
            return @{ Ok = $false; Reason = "$project is not installed in that venv" }
        }
    }
    $skipped = if ($marked -gt 0) { "; $marked marker-only pin(s) skipped as platform-specific" } else { '' }
    return @{
        Ok = $true
        Reason = "$($required.Count) pinned distributions at their locked versions, both projects installed$skipped"
    }
}

function Find-QaAdoptableVenv {
    # The newest existing venv that already holds the environment this key describes.
    param(
        [Parameter(Mandatory)][string]$VenvsDir,
        [Parameter(Mandatory)][string]$SkipKey,
        [Parameter(Mandatory)][string]$LockPath
    )
    $candidates = Get-ChildItem -LiteralPath $VenvsDir -Directory -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -ne $SkipKey } |
        Sort-Object LastWriteTime -Descending
    foreach ($candidate in $candidates) {
        $python = Join-Path $candidate.FullName $(if ($IsWindows) { 'Scripts\python.exe' } else { 'bin/python' })
        if (-not (Test-Path -LiteralPath $python)) { continue }
        $check = Test-QaVenvMatchesLock -VenvPython $python -LockPath $LockPath
        if ($check.Ok) { return @{ Path = $candidate.FullName; Name = $candidate.Name; Reason = $check.Reason } }
        Write-Host "  not adopting $($candidate.Name): $($check.Reason)"
    }
    return $null
}

function Set-QaPipEnvironment {
    param([Parameter(Mandatory)][string]$QaHome)
    # Every pip invocation in this script inherits these: the cache lives on the
    # runner's disk, and pip never prompts or phones home for a version check.
    $env:PIP_CACHE_DIR = Join-Path $QaHome 'pip-cache'
    $env:PIP_DISABLE_PIP_VERSION_CHECK = '1'
    $env:PIP_NO_INPUT = '1'
    New-Item -ItemType Directory -Force -Path $env:PIP_CACHE_DIR | Out-Null
}

function Get-QaWheelhouseReport {
    param([Parameter(Mandatory)][string]$Wheelhouse)
    if (-not (Test-Path -LiteralPath $Wheelhouse)) { return '0 wheels, 0.0 MB' }
    $files = Get-ChildItem -LiteralPath $Wheelhouse -File -ErrorAction SilentlyContinue
    $mb = if ($files) { [math]::Round((($files | Measure-Object -Property Length -Sum).Sum) / 1MB, 1) } else { 0 }
    return "$($files.Count) wheels, $mb MB"
}

function Initialize-QaEnv {
    <#
    Returns the python executable of a venv that has the API and the licence CLI
    installed. Installs nothing when the key matches. Never touches the network
    unless -Prime is passed.
    #>
    param(
        [Parameter(Mandatory)][string]$RepoRoot,
        [Parameter(Mandatory)][string]$Python,
        [switch]$Prime,
        # A metered machine can forbid filling the wheelhouse. Nothing else should: on a
        # GitHub-hosted runner there is no meter and nothing persists between jobs.
        [switch]$NoPrime,
        [switch]$Refresh,
        [string]$QaHome = ''
    )
    $home_ = Get-QaHome -Override $QaHome
    $wheelhouse = Join-Path $home_ 'wheelhouse'
    $key = Get-QaEnvKey -RepoRoot $RepoRoot -Python $Python
    $venv = Join-Path (Join-Path $home_ 'venvs') $key
    $marker = Join-Path $venv '.qa-key'
    $venvPython = Join-Path $venv $(if ($IsWindows) { 'Scripts\python.exe' } else { 'bin/python' })
    Set-QaPipEnvironment -QaHome $home_
    New-Item -ItemType Directory -Force -Path (Join-Path $home_ 'venvs') | Out-Null

    Write-Host "  qa home:     $home_"
    Write-Host "  dependency key: $key"
    Write-Host "  wheelhouse:  $wheelhouse ($(Get-QaWheelhouseReport -Wheelhouse $wheelhouse))"

    if ($Refresh -and (Test-Path -LiteralPath $venv)) {
        Write-Host "  -Refresh: deleting $venv"
        Remove-Item -Recurse -Force $venv
    }
    if ((Test-Path -LiteralPath $marker) -and ((Get-Content -LiteralPath $marker -Raw).Trim() -eq $key)) {
        Write-Host "  reusing $venv - nothing installed, nothing downloaded" -ForegroundColor Green
        return $venvPython
    }

    $lock = Join-Path $RepoRoot 'apps\api\requirements.lock'
    $devLock = Join-Path $RepoRoot 'apps\api\requirements-dev.lock'

    # Adopt before building. When the key has moved but the dependency declarations
    # have not, the venv this machine already has IS the venv this key describes, and
    # copying it costs nothing on a metered connection. What makes that a measurement
    # rather than a guess is Test-QaVenvMatchesLock: every distribution the lock pins
    # must be installed at that version, every dev pin too, and both projects present.
    # A venv built for a different dependency set fails that check and is left alone.
    #
    # Only the offline path adopts. -Prime means "fill the wheelhouse and build", and
    # a fresh build is exactly what it should produce.
    if (-not (Test-Path -LiteralPath $venvPython) -and -not $Prime) {
        $donor = Find-QaAdoptableVenv -VenvsDir (Join-Path $home_ 'venvs') -SkipKey $key -LockPath $lock
        if ($donor) {
            Write-Host "  adopting $($donor.Name) for key $key - nothing downloaded"
            Write-Host "  why that is safe: $($donor.Reason)"
            # A copy, not a move: the console-script wrappers in Scripts\ still name the
            # donor's interpreter, so leaving the donor in place keeps them pointing at a
            # python that exists. The suite runs "$venvPython -m <tool>" everywhere and
            # never those wrappers, and an install only happens when the key misses again.
            Copy-Item -LiteralPath $donor.Path -Destination $venv -Recurse -Force
            $copied = Test-QaVenvMatchesLock -VenvPython $venvPython -LockPath $lock
            if (-not $copied.Ok) {
                Remove-Item -Recurse -Force $venv
                throw "the adopted copy does not satisfy the lock: $($copied.Reason)"
            }
            Set-Content -LiteralPath $marker -Value $key -Encoding ascii
            Write-Host "  adopted; marker written for key $key" -ForegroundColor Green
            return $venvPython
        }
    }

    if (-not (Test-Path -LiteralPath $venvPython)) {
        Write-Host "  creating the virtualenv (this dependency set is new on this machine)"
        & $Python -m venv $venv | Out-Host
        if ($LASTEXITCODE -ne 0) { throw 'could not create the virtualenv' }
    }

    # PRIME ON DEMAND, NOT ON A FLAG SOMEONE HAS TO REMEMBER.
    #
    # 24 Dec 2026: two suite runs failed 23 seconds in with "the wheelhouse ... is missing
    # setuptools/wheel - run with -Prime once". The dependency key was the same one a primed run had
    # built 73 minutes earlier - because suite-windows.yml runs on windows-latest, which is a fresh
    # VM for every job. Nothing persists there by design, so an ordinary run can never work, and the
    # flag that was supposed to be exceptional was the only way to run at all. A flag that must be
    # remembered is a flag that gets forgotten at the worst moment, and the failure mode is a run
    # that refuses after a forty-minute queue. So the script decides: if the wheelhouse cannot
    # satisfy the environment, fill it and say so. -NoPrime is the opt-out for a metered machine, and
    # the cost is printed as a number - seconds and megabytes - rather than left as a surprise.
    $primeWheelhouse = {
        Write-Host "  PRIMING the wheelhouse (this is the only mode that uses the network)"
        $primeStarted = Get-Date
        New-Item -ItemType Directory -Force -Path $wheelhouse | Out-Null
        $steps = @(
            # The runtime set, hash-pinned.
            @('-m', 'pip', 'download', '--dest', $wheelhouse, '--require-hashes', '-r', $lock),
            # THE DEV SET, FROM ITS OWN LOCK RATHER THAN FROM A LIST IN THIS FILE. The list that
            # used to sit here named most of the [dev] extra and missed time-machine, so the
            # offline install of `apps/api[dev]` failed on a clean runner with "from versions:
            # none" - the third environment failure in a row that was a hand-maintained set
            # sitting beside a file that could have generated it.
            @('-m', 'pip', 'download', '--dest', $wheelhouse, '--require-hashes', '-r', $devLock),
            # The build backend, which the dev lock does not carry because it is not a dependency
            # of the project - pip needs it to build the editable install.
            @('-m', 'pip', 'download', '--dest', $wheelhouse, 'setuptools>=69', 'wheel', 'pip'),
            # The licence CLI's own pins (its cryptography is deliberately different
            # from the API's; see the note in the report).
            @('-m', 'pip', 'download', '--dest', $wheelhouse, 'cryptography==49.0.0', 'pydantic==2.13.4')
        )
        foreach ($step in $steps) {
            & $Python @step | Out-Host
            if ($LASTEXITCODE -ne 0) { throw "priming failed: python $($step -join ' ')" }
        }
        Write-Host "  wheelhouse now holds $(Get-QaWheelhouseReport -Wheelhouse $wheelhouse)" -ForegroundColor Green
        Write-Host "  priming took $([math]::Round(((Get-Date) - $primeStarted).TotalSeconds, 1))s"
    }
    if ($Prime) { & $primeWheelhouse }

    # THE WHEELHOUSE HAS TO BE ABLE TO ANSWER BEFORE IT IS ASKED. A hosted runner starts with
    # neither a venv nor a wheelhouse, so this is the normal path there and the exception on a
    # machine that keeps both.
    $hasWheels = (Test-Path -LiteralPath $wheelhouse) -and
        [bool](Get-ChildItem -LiteralPath $wheelhouse -Filter 'setuptools-*.whl' -ErrorAction SilentlyContinue)
    if (-not $hasWheels -and -not $Prime) {
        if ($NoPrime) {
            throw "the wheelhouse at $wheelhouse is empty or incomplete and -NoPrime forbids filling it"
        }
        Write-Host "  the wheelhouse is empty or incomplete on this machine - filling it before installing"
        & $primeWheelhouse
    }

    # From here on: no index, no network. A missing wheel fails loudly and says how to
    # get it, which is the point - a silent fetch is what this replaces.
    $offline = @('--no-index', '--find-links', $wheelhouse)
    & $venvPython -m pip install --quiet --no-build-isolation @offline setuptools wheel | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "the wheelhouse at $wheelhouse is missing setuptools/wheel - run with -Prime once" }
    $apiWithExtras = "$(Join-Path $RepoRoot 'apps\api')[dev]"
    & $venvPython -m pip install --quiet --no-build-isolation @offline -e $apiWithExtras | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "the wheelhouse at $wheelhouse cannot satisfy apps/api[dev] - run with -Prime once" }
    & $venvPython -m pip install --quiet --no-build-isolation @offline -e (Join-Path $RepoRoot 'tools\license-cli') | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "the wheelhouse at $wheelhouse cannot satisfy tools/license-cli - run with -Prime once" }

    Set-Content -LiteralPath $marker -Value $key -Encoding ascii
    Write-Host "  installed from the wheelhouse; marker written for key $key" -ForegroundColor Green
    return $venvPython
}
