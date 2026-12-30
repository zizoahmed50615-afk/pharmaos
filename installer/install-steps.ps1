# installer/install-steps.ps1 - admin-time install steps (M5), called from NSIS.
# First-run secrets/initdb/migrate/task-registration happen in the DAILY
# USER's session (Electron first-run) - never here (decisions 2/3/4).
#
# Failure policy: this script must never report success for work it did not do.
# It writes the step it is entering to ProgramData\PharmaOS\logs\install-status.txt
# BEFORE running that step (so a hang leaves the last step entered), keeps a
# transcript of everything it prints, and exits non-zero when a step fails.
# installer.nsh turns a non-zero exit into a failed install, so a device can no
# longer finish "successfully" with a broken data layout.
$ErrorActionPreference = 'Stop'

$data = Join-Path $env:PROGRAMDATA 'PharmaOS'
$logDir = Join-Path $data 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$statusPath = Join-Path $logDir 'install-status.txt'
$transcriptPath = Join-Path $logDir ("install-{0}.log" -f (Get-Date -Format 'yyyyMMdd-HHmmss'))

function Write-Status([string]$text) {
    # The status file is the contract: it must survive a hang or a kill, so it is
    # appended and flushed per step rather than held in memory.
    try { "$(Get-Date -Format o) $text" | Add-Content -Path $statusPath -Encoding UTF8 } catch { }
}

function Assert-Exit([string]$label) {
    # $LASTEXITCODE is only ever set by a native executable. After a cmdlet it is
    # either unset (a fresh script) or still holding the previous native command's
    # code, so a check here says nothing about the cmdlet. Asserting after
    # New-Item therefore threw on a clean machine, with an empty code, and failed
    # the install: "create-data-layout FAILED: New-Item backups exited".
    # Cmdlet failures are already terminating because $ErrorActionPreference is
    # 'Stop'; native failures are not, which is why the checks after icacls and
    # pg_ctl stay. The value is consumed here so a later assertion cannot read a
    # stale code from an earlier command.
    if ($null -eq $LASTEXITCODE) { return }
    $code = $LASTEXITCODE
    $global:LASTEXITCODE = $null
    if ($code -ne 0) { throw "$label exited $code" }
}


function Get-ClusterConfigReader([string]$Path) {
    # Which principal postgres keeps can read this file? It drops Administrators
    # from its own token (pgwin32_set_restricted_token), so what counts is its own
    # user SID, BUILTIN\Users, Authenticated Users or Everyone. Returns the SID
    # that can, or $null, or the string 'unreadable' when the ACL itself could not
    # be read - which must never be mistaken for "fine".
    #
    # Get-Acl is not used: under the installer's powershell.exe it failed with
    # "The 'Get-Acl' command was found in the module 'Microsoft.PowerShell.Security',
    # but the module could not be loaded" and failed the install at this step. The
    # .NET call needs no module, and asking for SecurityIdentifier returns SIDs
    # rather than localized names, which matters on an Arabic Windows.
    try {
        $acl = [System.IO.File]::GetAccessControl($Path)
    }
    catch {
        Write-Host "  could not read the ACL of $Path : $($_.Exception.Message)"
        return 'unreadable'
    }
    $keep = @($installerUserSid, 'S-1-5-32-545', 'S-1-5-11', 'S-1-1-0')
    $read = [System.Security.AccessControl.FileSystemRights]::Read
    foreach ($rule in $acl.GetAccessRules($true, $true, [System.Security.Principal.SecurityIdentifier])) {
        if ($rule.AccessControlType -ne 'Allow') { continue }
        if (($rule.FileSystemRights -band $read) -ne $read) { continue }
        if ($keep -contains $rule.IdentityReference.Value) { return $rule.IdentityReference.Value }
    }
    return $null
}

try { Start-Transcript -Path $transcriptPath -Force | Out-Null } catch { }

$step = 'start'
Write-Status "step=$step"
$code = 0
try {
    $step = 'stop-running-processes'
    Write-Status "step=$step"
    # Nothing to stop on a first install; a failure here is not a failure of the
    # install, so it stays non-fatal by design.
    Stop-Process -Name pharmaos-api -Force -ErrorAction SilentlyContinue
    Stop-Process -Name node -Force -ErrorAction SilentlyContinue

    $step = 'stop-previous-postgres'
    Write-Status "step=$step"
    $pgData = Join-Path $data 'pgdata'
    # A 32-bit installer process sees PROGRAMFILES as "C:\Program Files (x86)",
    # where the product is not installed. ProgramW6432 is the 64-bit path from
    # either kind of process. Run 49190943272 skipped a check without a word
    # because Test-Path against $env:PROGRAMFILES was false.
    $productRoot = $env:ProgramW6432
    if (-not $productRoot) { $productRoot = $env:PROGRAMFILES }
    Write-Host "product root: $productRoot"
    $pgCtl = Join-Path $productRoot 'PharmaOS\resources\pg\bin\pg_ctl.exe'
    if ((Test-Path $pgCtl) -and (Test-Path (Join-Path $pgData 'postmaster.pid'))) {
        # No pipe: pg_ctl is the binary that detaches a postmaster, and a pipe on
        # its output is a handle a child can hold open. Its output goes to the
        # install transcript, where a human looks for it anyway.
        & $pgCtl -D $pgData stop -m fast
        Assert-Exit 'pg_ctl stop'
    }

    # Data layout (decision 3): the data root stays admin-owned/read-only for
    # normal users, while the runtime-owned subdirectories are explicitly
    # writable. pgdata must exist before first-run: initdb cannot create a child
    # directory below the protected ProgramData root as the daily user.
    $step = 'create-data-layout'
    Write-Status "step=$step"
    $installerUserSid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    New-Item -ItemType Directory -Force -Path (Join-Path $data 'backups') | Out-Null
    Assert-Exit 'New-Item backups'
    New-Item -ItemType Directory -Force -Path $logDir | Out-Null
    Assert-Exit 'New-Item logs'
    New-Item -ItemType Directory -Force -Path $pgData | Out-Null
    Assert-Exit 'New-Item pgdata'

    # The licensing reconciler keeps one MAC-authenticated clock record directly
    # under the data root (the second copy is in HKCU).  The root is intentionally
    # read-only for ordinary users, so create the file while elevated and grant
    # Modify only to the installing/daily account below.  Without this explicit
    # ACL activation can appear to work in the current process, but the next API
    # boot fails when it tries to reseed the file store and reports E-LIC-007.
    # THE DIRECTORY, NOT THE FILE. This used to New-Item an EMPTY license-store.json here, so that
    # the ACL step below had something to grant on - and the API's first boot then read a present,
    # unparseable store, logged "programdata:corrupt" and set it aside as absent. There was no key
    # in the file to disagree with; the installer was creating a store the product could only call
    # corrupt. The product writes the file itself when it has a record to put in it
    # (licensing/external_stores.py write_store), and the directory is what needs to exist first.
    $step = 'create-license-store'
    Write-Status "step=$step"
    $licenseStore = Join-Path $data 'license-store.json'
    $licenseStoreDir = $data
    if (-not (Test-Path $licenseStoreDir)) {
        New-Item -ItemType Directory -Force -Path $licenseStoreDir | Out-Null
        Assert-Exit 'New-Item license-store directory'
    }

    # Users (S-1-5-32-545): Modify on the data dirs the app writes into; the
    # PharmaOS root stays admin-owned (Users: read via RX inheritance).
    $step = 'grant-runtime-dir-acls'
    Write-Status "step=$step"
    icacls (Join-Path $data 'backups') /grant '*S-1-5-32-545:(OI)(CI)M' /T | Out-Null
    Assert-Exit 'icacls backups'
    icacls $logDir /grant '*S-1-5-32-545:(OI)(CI)M' /T | Out-Null
    Assert-Exit 'icacls logs'

    # PostgreSQL must be readable and writable by the daily PharmaOS user. A
    # per-machine installer can be elevated under a different administrator than
    # the account that later runs the app, so granting only the elevated SID makes
    # the runtime unable to read PG_VERSION and falsely starts device-init. The
    # local Users group is the stable identity for the offline single-device app;
    # SYSTEM and Administrators retain full recovery/maintenance access.
    $step = 'grant-pgdata-acls'
    Write-Status "step=$step"
    $installerUserModify = "*$installerUserSid`:(OI)(CI)M"
    $dailyUsersModify = '*S-1-5-32-545:(OI)(CI)M'
    # Run 49184129428: this used to be
    #   icacls $pgData /inheritance:r /grant SYSTEM:F Administrators:F \
    #          Users:(OI)(CI)M installer:(OI)(CI)M /T
    # and it broke a cluster that was working. (OI)(CI) is only valid on a
    # directory, so on every FILE icacls applied just the two grants that carry no
    # inheritance flags - SYSTEM and Administrators - while /inheritance:r removed
    # the entry the file had inherited from pgdata. postgresql.conf ended up as
    #   D:PAI(A;;FA;;;SY)(A;;FA;;;BA)
    # with its owner's entry gone. postgres.exe drops the Administrators group from
    # its own token, so seventeen seconds later the server could not read its own
    # configuration: "could not access the server configuration file ... Permission
    # denied". The first install never hit it because initdb had not yet created
    # those files; every upgrade would.
    #
    # So: grant the DIRECTORY, let inheritance carry to files created later, and
    # never rewrite an existing file's ACL. Nothing that already works is touched.
    icacls $pgData /grant '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' `
        $dailyUsersModify $installerUserModify | ForEach-Object { Write-Host "  icacls pgdata: $_" }
    Assert-Exit 'icacls pgdata'
    icacls $data /inheritance:r /grant '*S-1-5-18:F' '*S-1-5-32-544:F' '*S-1-5-32-545:RX' | ForEach-Object { Write-Host "  icacls data root: $_" }
    Assert-Exit 'icacls data root'

    # Two questions, in this order, because the first one must not depend on the
    # second being able to run.
    #
    # 1. Does the configuration grant read to a principal postgres keeps? It drops
    #    the Administrators group from its own token, so an entry for Administrators
    #    alone is not enough. This is checked from the ACL, so it works whatever the
    #    product path turns out to be.
    # 2. Then ask postgres itself, which is the same read that failed on run
    #    49184129428. If the binary cannot be found, say so instead of passing.
    $pgConf = Join-Path $pgData 'postgresql.conf'
    $aclVerdict = 'no cluster yet'
    if (Test-Path -LiteralPath $pgConf) {
        $reader = Get-ClusterConfigReader -Path $pgConf
        if ($reader -eq 'unreadable') {
            $aclVerdict = 'acl unreadable'
            Write-Host "  the ACL could not be read, so the postgres read below has to settle it on its own"
        }
        elseif ($reader) {
            $aclVerdict = "readable by $reader"
            Write-Host "  postgresql.conf is readable by $reader"
        }
        else {
            # Files stripped by an install that ran the old recursive line: add the
            # entries back, never remove any, and without inheritance flags, which a
            # file cannot hold.
            Write-Host "  postgresql.conf is readable by nothing postgres keeps; granting the existing files explicitly"
            icacls $pgData /T /grant '*S-1-5-18:F' '*S-1-5-32-544:F' '*S-1-5-32-545:M' "*$installerUserSid`:(M)" | ForEach-Object { Write-Host "  icacls pgdata repair: $_" }
            Assert-Exit 'icacls pgdata repair'
            $reader = Get-ClusterConfigReader -Path $pgConf
            if (-not $reader -or $reader -eq 'unreadable') {
                throw "postgresql.conf is still readable by nothing postgres keeps after the repair; this device would not start"
            }
            $aclVerdict = "repaired, readable by $reader"
            Write-Host "  repaired: postgresql.conf is readable by $reader"
        }
    }
    else {
        Write-Host "  no cluster on this device yet; first-run creates it and inherits the grant above"
    }

    # postgres.exe cannot be the probe from here. Started by an elevated installer
    # it refuses outright - "Execution of PostgreSQL by a user with administrative
    # permissions is not permitted" - which is why pg_ctl exists and why the
    # rehearsal starts the server through it. Run 49200184363 failed the install
    # proving that, after the ACL repair had already worked.
    #
    # So the install asserts the two things it can: the ACL grants a principal
    # postgres keeps, and the file opens. That the server itself then reads it is
    # proven by the rehearsal, which starts it a minute later, and by pg.log.
    if (Test-Path -LiteralPath $pgConf) {
        try {
            $stream = [System.IO.File]::Open($pgConf, [System.IO.FileMode]::Open, [System.IO.FileAccess]::Read, [System.IO.FileShare]::ReadWrite)
            $stream.Dispose()
            Write-Host "  postgresql.conf opens for reading"
        }
        catch {
            throw "postgresql.conf could not be opened for reading: $($_.Exception.Message)"
        }
    }
    if ($aclVerdict -eq 'acl unreadable') {
        throw "the ACL of ${pgConf} could not be read, so nothing established that postgres can read its configuration"
    }
    Write-Host "  cluster configuration check: $aclVerdict"

    # The file itself needs no inheritance flags: the daily account may update
    # it, while SYSTEM and Administrators retain recovery access. Grant the Users
    # GROUP (not only the installing account) Modify: an administrator installs
    # but a different daily account runs the app, and a missing/stale per-SID
    # grant made the API fail every licensing write (E-LIC-007 / PermissionError
    # -> status "error" -> middleware 503s all business routes; observed live in
    # the 2026-10-30 VM round). Tampering risk is covered by the MAC over the
    # record (LOCK-2) - a forged file degrades licensing, it cannot extend it.
    $step = 'grant-license-store-acls'
    Write-Status "step=$step"
    $installerUserFileModify = "*$installerUserSid`:(M)"
    # THE STORE MAY NOT EXIST YET. The step above creates the directory and leaves the file to the
    # product, which writes it when it has a record to put in it - so this grant has to land on the
    # directory and be inherited by the file, or on the file when it is already there. The first
    # version of this change kept the icacls call on the file and the install died at this step with
    # "icacls license-store exited 87" (invalid parameter, because the path was empty), which is the
    # installer refusing to install the product over a file it had stopped creating.
    if (Test-Path $licenseStore) {
        icacls $licenseStore /inheritance:r /grant '*S-1-5-18:F' '*S-1-5-32-544:F' '*S-1-5-32-545:(M)' $installerUserFileModify | Out-Null
        Assert-Exit 'icacls license-store'
    } else {
        icacls $data /grant '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' '*S-1-5-32-545:(OI)(CI)M' "*$installerUserSid`:(OI)(CI)M" | Out-Null
        Assert-Exit 'icacls license-store directory'
    }

    # Licence state that must outlive a database restore - the high-water mark,
    # the revocation mirror and the restore-review marker - used to live inside
    # pgdata, which belongs to the PostgreSQL service account. On the 13 Dec 2026
    # install the boot's re-grant of pgdata died on ".license-highwater: Access is
    # denied" and the product never started. It lives here now, with the same
    # grants as the licence store, so no cluster-owned directory holds our files.
    $step = 'grant-license-state-acls'
    Write-Status "step=$step"
    $licenseState = Join-Path $data 'license-state'
    if (-not (Test-Path $licenseState)) {
        New-Item -ItemType Directory -Force -Path $licenseState | Out-Null
    }
    Assert-Exit 'New-Item license-state'
    icacls $licenseState /inheritance:r /grant '*S-1-5-18:F' '*S-1-5-32-544:F' '*S-1-5-32-545:(M)' $installerUserFileModify | Out-Null
    Assert-Exit 'icacls license-state'

    # VC++ redistributable: NOT required for the pinned binaries
    # (check-vcredist.ps1 verdict: none - statically-linked CRT). Re-run that
    # script if the PG pin changes; ship vc_redist only when the verdict flips.

    # Security: do not change Windows Defender policy during installation. A broad
    # Program Files/ProgramData exclusion would make the application directories a
    # blind spot for malware. Signed binaries and a clean VM test are preferred;
    # any site-specific Defender policy belongs to the administrator.

    # THE TILL GATEWAY IS PART OF THE INSTALL. The gate's first run on a fresh install
    # (50757850015) found it absent entirely: no binary, no helper, no config, nothing
    # on :9443 - because this script never laid it down and the helper's own README
    # asked a person to run an elevated script once, after the data root existed. A
    # pharmacy with a second till cannot start its day inside a README, so both
    # artifacts ship in resources\ and land here.
    #
    # THE CADDYFILE IS NOT WRITTEN HERE, DELIBERATELY. The API generates it from
    # installation_state.till_lan_access and rewrites it when that switch moves; a
    # second writer of the file that decides which tills reach the API would be two
    # sources of truth for the same fact. The installer puts the binary and the helper
    # where that generator expects them, and the first API run writes the config in
    # the OFF state, which is what a fresh install must be.
    $step = 'install-till-gateway'
    Write-Status "step=$step"
    $caddyDir = Join-Path $data 'caddy'
    New-Item -ItemType Directory -Force -Path $caddyDir | Out-Null
    Assert-Exit 'New-Item caddy'
    $shippedCaddy = Join-Path $productRoot 'PharmaOS\resources\caddy\caddy.exe'
    if (-not (Test-Path -LiteralPath $shippedCaddy -PathType Leaf)) {
        throw "the installer shipped no caddy.exe at $shippedCaddy; the till gateway cannot run without it"
    }
    Copy-Item -LiteralPath $shippedCaddy -Destination (Join-Path $caddyDir 'caddy.exe') -Force
    # THE FOLDER HOLDS THE GATEWAY TOKEN, SO IT IS NOT A USERS FOLDER. Until 30 December 2026 this
    # granted Users Modify with inheritance, so on a shared pharmacy PC any local Windows account
    # could read Caddyfile.tills and the token in it - and TG.8 printed the ACL and asked a human,
    # which is how a hole survives a gate for a year. The rule is now explicit: Modify for SYSTEM,
    # Administrators and the account that RUNS the product, with inheritance removed so nothing broad
    # leaks in from the data root, and NO Read left behind for Users - Read is the leak. TG.8 now
    # measures this instead of asking.
    #
    # THE RUNTIME ACCOUNT IS NOT ALWAYS THE INSTALL ACCOUNT. This script runs elevated, so its own
    # SID is whoever launched setup; PharmaOS itself runs as the account logged on at the console,
    # and that is the account the wizard registers the scheduled tasks under. On the normal path they
    # are the same person. When they are not - IT installs as Administrator, the pharmacist runs
    # PharmaOS as "pharmacy" - an ACL built only on the install SID locks the product out of the
    # folder it must rewrite, and the write-failure message becomes the first thing a pharmacist
    # sees on a working install. So the console user is granted too, and only when it differs.
    $runtimeSids = @("*$installerUserSid")
    try {
        $consoleUser = (Get-CimInstance Win32_ComputerSystem -ErrorAction Stop).UserName
        if ($consoleUser) {
            $consoleSid = (New-Object System.Security.Principal.NTAccount($consoleUser)).Translate([System.Security.Principal.SecurityIdentifier]).Value
            if ($consoleSid -and $consoleSid -ne $installerUserSid) {
                $runtimeSids += "*$consoleSid"
                Write-Status "caddy acl: console user $consoleUser ($consoleSid) granted Modify as the runtime account"
            }
        }
    }
    catch {
        Write-Status "caddy acl: console user unknown ($($_.Exception.Message)); granting the install account only"
    }
    icacls $caddyDir /inheritance:r /grant '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' ($runtimeSids | ForEach-Object { $_ + ':(OI)(CI)M' }) | Out-Null
    Assert-Exit 'icacls caddy'
    icacls (Join-Path $caddyDir 'caddy.exe') /grant '*S-1-5-32-545:RX' | Out-Null
    Assert-Exit 'icacls caddy.exe'
    $helperInstaller = Join-Path $productRoot 'PharmaOS\resources\till-gateway\Install-TillGatewayHelper.ps1'
    if (-not (Test-Path -LiteralPath $helperInstaller -PathType Leaf)) {
        throw "the installer shipped no till-gateway helper installer at $helperInstaller"
    }
    # THE HELPER'S OWN PASS/FAIL LINES ARE THE REASON IT REFUSED, so they are kept. It exits 1
    # with a list of checks it failed, and on a runner that list was going nowhere: measured
    # 21 Dec, run 50771032907, step 10 failed with "Install-TillGatewayHelper exited 1" and
    # the checks that produced it were not readable from anywhere. Redirected to a file the
    # workflow's failure step prints.
    $helperLog = Join-Path $logDir 'till-gateway-helper.log'
    & powershell -NoProfile -ExecutionPolicy Bypass -File $helperInstaller -Root $data -SourceDir (Split-Path -Parent $helperInstaller) *> $helperLog
    $helperCode = $LASTEXITCODE
    Get-Content -LiteralPath $helperLog -ErrorAction SilentlyContinue | ForEach-Object { Write-Host $_ }
    if ($helperCode -ne 0) {
        throw "Install-TillGatewayHelper exited $helperCode; its own checks are in $helperLog"
    }

    # Tasks are registered by FIRST-RUN (daily user, decision 2).
    # Test hook: a deliberate failure proves the exit path is wired end to end.
    # Set PHARMAOS_INSTALL_STEPS_FORCE_FAIL=1 to make this script fail on purpose.
    if ($env:PHARMAOS_INSTALL_STEPS_FORCE_FAIL) {
        $step = 'forced-failure-for-test'
        Write-Status "step=$step"
        throw 'forced failure requested by PHARMAOS_INSTALL_STEPS_FORCE_FAIL'
    }

    $step = 'done'
    Write-Status "step=$step"
} catch {
    $failure = $_.Exception.Message
    Write-Status ("step={0} FAILED: {1}" -f $step, $failure)
    # A SECOND COPY, BECAUSE THE FIRST ONE IS BEST-EFFORT. Write-Status swallows its own
    # failure so that a locked status file cannot mask the original error - which also
    # means a failed append leaves the reason nowhere at all. Measured 21 Dec, run
    # 50763952067: step 10 went red, the status file ended at "step=install-till-gateway"
    # with no FAILED line, Start-Transcript had never started, and the only thing anyone
    # could see was the step's name. This file is written directly, and the workflow step
    # that reports an install failure reads it.
    try {
        Set-Content -Path (Join-Path $logDir 'install-failure.txt') -Encoding UTF8 -Value @(
            "step=$step",
            "message=$failure",
            "stack=$($_.ScriptStackTrace)",
            "at=$((Get-Date).ToUniversalTime().ToString('o'))"
        )
    } catch { }
    Write-Host "install-steps failed at ${step}: $failure"
    $code = 1
}

try { Stop-Transcript | Out-Null } catch { }
exit $code
