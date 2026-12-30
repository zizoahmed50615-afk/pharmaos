# installer/upgrade-process.ps1 - stop the running product before NSIS replaces
# its files, and put back what was running afterwards.
#
# Why this exists. install-steps.ps1 already stops the API and the cluster, but
# NSIS runs it from customInstall, which is AFTER installApplicationFiles has
# written the new files (installSection.nsh). A running pharmaos-api.exe cannot
# be overwritten, so the install never reaches the step that would have stopped
# it. Run 49227630387 sat for ten minutes and install-status.txt never got a
# step=start line: the installer was stuck before install-steps.ps1 ran at all,
# and the job's cleanup had to kill it ("Terminate orphan process: pid (17332)
# (PharmaOS-Setup-1.1.0)"). A pharmacy that upgrades with PharmaOS running, which
# is the normal case because the product registers scheduled tasks, met a silent
# hang.
#
# So this script has two phases:
#   -Phase stop    customInit, before a single file is written. Records what is
#                  running, stops it, and waits for each process to actually go.
#                  A process that will not stop is named with its pid, what was
#                  already stopped is put back, and the install is failed - it
#                  does not wait.
#   -Phase resume  after the install, on the success path and on every abort
#                  path. Starts the cluster, the API and the app again, in that
#                  order, and reports what it could not bring back.
#
# The resume file is written BEFORE anything is stopped, so a crash half way
# through leaves enough behind to put the device back. The resume claims the file
# by renaming it, so the two callers (customInstall and the abort handler) cannot
# both start the product.
#
# PowerShell 5.1 runs this (NSIS starts powershell.exe), so: no ternaries, no
# null-coalescing, and no modules - Get-Acl cannot load under this host.

param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('stop', 'resume', 'watch')]
    [string]$Phase,
    # The installer process the watch phase waits for.
    [int]$InstallerPid = 0
)

$ErrorActionPreference = 'Stop'

$data = Join-Path $env:PROGRAMDATA 'PharmaOS'
$logDir = Join-Path $data 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$statusPath = Join-Path $logDir 'upgrade-status.txt'
$resumePath = Join-Path $logDir 'upgrade-resume.json'
$claimPath = Join-Path $logDir 'upgrade-resume.claimed'
$pgData = Join-Path $data 'pgdata'
$pgLog = Join-Path $logDir 'pg.log'

# A 32-bit installer process sees PROGRAMFILES as "C:\Program Files (x86)"; the
# product is not there. ProgramW6432 is the 64-bit path from either kind of
# process (the same defect that made run 49190943272 skip a check silently).
$productRoot = $env:ProgramW6432
if (-not $productRoot) { $productRoot = $env:PROGRAMFILES }
$installRoot = (Join-Path $productRoot 'PharmaOS').TrimEnd('\') + '\'
$pgCtl = Join-Path $productRoot 'PharmaOS\resources\pg\bin\pg_ctl.exe'

function Write-Status([string]$Text) {
    # Appended and flushed per line, like install-status.txt: the point is that it
    # survives a hang or a kill, and the rehearsal reads it.
    try { "$(Get-Date -Format o) $Phase $Text" | Add-Content -Path $statusPath -Encoding UTF8 } catch { }
    Write-Host "upgrade $Phase : $Text"
}

function Get-ApiProcesses {
    @(Get-CimInstance Win32_Process -Filter "Name='pharmaos-api.exe'" -ErrorAction SilentlyContinue)
}

function Get-AppProcesses {
    @(Get-Process -Name PharmaOS -ErrorAction SilentlyContinue)
}

function Get-ProcessesUnderInstallRoot {
    # The app runs the web server as a CHILD process (resources\web\node.exe), and
    # Stop-Process on the parent does not take the child with it. That orphan keeps
    # the install folder locked, and then the OLD uninstaller that electron-builder
    # runs on an upgrade cannot rename or replace those files and aborts - exit 2,
    # which is not one of this installer's own codes. So the sweep is by PATH, not by
    # name: anything still running out of the install folder has to go before the
    # files are replaced.
    #
    # Win32_Process, not Get-Process: this runs under the installer's 32-bit
    # powershell.exe, which cannot read the path of a 64-bit process. The trailing
    # backslash and OrdinalIgnoreCase matter - without them "C:\Program Files\PharmaOS"
    # also matches a folder called PharmaOSOld.
    if (-not $installRoot) { return @() }
    @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
            $_.ProcessId -ne $PID -and $_.ExecutablePath -and
            $_.ExecutablePath.StartsWith($installRoot, [System.StringComparison]::OrdinalIgnoreCase)
        })
}

function Get-RestartRecord($ProcessId) {
    # The API is usually started by a launcher (the rehearsal's .cmd that sets
    # API_PORT, or the product's own orchestrator). Restarting the launcher
    # reproduces the environment; restarting pharmaos-api.exe bare would not. One
    # level up is enough for both, and it is recorded as it was, not guessed.
    $api = Get-CimInstance Win32_Process -Filter "ProcessId=$ProcessId" -ErrorAction SilentlyContinue
    if (-not $api) { return $null }
    $parent = Get-CimInstance Win32_Process -Filter "ProcessId=$($api.ParentProcessId)" -ErrorAction SilentlyContinue
    if ($parent -and $parent.ExecutablePath) {
        $name = "$($parent.Name)"
        $line = "$($parent.CommandLine)"
        if (($name -eq 'cmd.exe' -or $name -eq 'powershell.exe' -or $name -eq 'pwsh.exe') -and $line -match '\.(cmd|ps1)') {
            return [ordered]@{ pid = $ProcessId; path = $parent.ExecutablePath; command_line = $line }
        }
    }
    return [ordered]@{ pid = $ProcessId; path = $api.ExecutablePath; command_line = $api.CommandLine }
}

function Test-ClusterRunning {
    Test-Path -LiteralPath (Join-Path $pgData 'postmaster.pid')
}

function Wait-ProcessGone([int]$ProcessId, [int]$Seconds) {
    # Not Wait-Process: its -Timeout throws when the process is gone, and a
    # timeout there says nothing about whether the process actually stopped.
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        if (-not (Get-Process -Id $ProcessId -ErrorAction SilentlyContinue)) { return $true }
        Start-Sleep -Milliseconds 250
    }
    return (-not (Get-Process -Id $ProcessId -ErrorAction SilentlyContinue))
}

function Get-PgPort {
    # pg_isready needs a port. The cluster's own postgresql.conf is the only source
    # this script has; 5432 is PostgreSQL's default when the line is absent.
    $conf = Join-Path $pgData 'postgresql.conf'
    if (Test-Path -LiteralPath $conf) {
        $match = Select-String -LiteralPath $conf -Pattern '^\s*port\s*=\s*(\d+)' -ErrorAction SilentlyContinue |
            Select-Object -First 1
        if ($match) { return [int]$match.Matches[0].Groups[1].Value }
    }
    return 5432
}

function Test-PostgresReady {
    # pg_isready, with pg_ctl status as the fallback: it needs no port and reads
    # postmaster.pid. Either answering yes means the server is up.
    $pgIsReady = Join-Path (Split-Path -Parent $pgCtl) 'pg_isready.exe'
    if (Test-Path -LiteralPath $pgIsReady) {
        & $pgIsReady -h 127.0.0.1 -p (Get-PgPort) -q 2>$null
        if ($LASTEXITCODE -eq 0) { return $true }
    }
    if (Test-Path -LiteralPath $pgCtl) {
        # No -Wait: on Windows it waits for the process TREE. pg_ctl status starts nothing, but the
        # rule is unconditional so that nobody has to judge which call is safe.
        $status = Start-Process -FilePath $pgCtl -ArgumentList @('-D', $pgData, 'status') `
            -WindowStyle Hidden -PassThru
        $null = $status.WaitForExit(60000)
        if ($status.ExitCode -eq 0) { return $true }
    }
    return $false
}

function Start-RecordedProcess($Record) {
    # Restart with the command line it had. The rehearsal starts the API through a
    # launcher .cmd that carries API_PORT, and the product's own orchestrator
    # starts it with its environment set: a bare exe would come back on the default
    # port and on different settings, so the command line that was running is the
    # only faithful restart.
    if (-not $Record.path) { return $false }
    if (-not (Test-Path -LiteralPath $Record.path)) { return $false }
    # Split on the FIRST TOKEN, not on the recorded path's length. Win32_Process
    # reports the command line as it was typed - "cmd.exe /c \"...\launcher.cmd\"" -
    # so the executable there is a bare name, not $Record.path. Comparing lengths
    # silently produced no arguments, the resume started cmd.exe with none, it
    # exited at once, and the API never came back: run 49266306980, upgrade-status
    # "started the API from C:\Windows\system32\cmd.exe" then "pharmaos-api.exe did
    # not come back", installer exit 2.
    $arguments = ''
    $line = "$($Record.command_line)"
    if ($line.StartsWith('"')) {
        $close = $line.IndexOf('"', 1)
        if ($close -gt 0) { $arguments = $line.Substring($close + 1).Trim() }
    }
    else {
        $space = $line.IndexOf(' ')
        if ($space -gt 0) { $arguments = $line.Substring($space + 1).Trim() }
    }
    if ($arguments) {
        Start-Process -FilePath $Record.path -ArgumentList $arguments -WorkingDirectory $data -WindowStyle Hidden | Out-Null
    }
    else {
        Start-Process -FilePath $Record.path -WorkingDirectory $data -WindowStyle Hidden | Out-Null
    }
    return $true
}

function Restore-Stopped($Stopped) {
    # Best effort, and deliberately before the failure is reported: a failed
    # upgrade that leaves the pharmacy's till down is worse than a failed upgrade.
    foreach ($api in $Stopped.api) { Start-RecordedProcess $api | Out-Null }
    foreach ($app in $Stopped.app) {
        if ($app.path -and (Test-Path -LiteralPath $app.path)) {
            Start-Process -FilePath $app.path | Out-Null
        }
    }
    if ($Stopped.cluster -and (Test-Path -LiteralPath $pgCtl) -and -not (Test-ClusterRunning)) {
        # Start-Process, not `&`: this call is inside a function, and PowerShell gives a command in a
        # function body a PIPE even when nothing captures it. pg_ctl exits, the postmaster it starts
        # inherits the write end, and the call does not return until the database stops. That is
        # exactly what hung the backup drill for fifteen minutes in run 52720413766 - and this is the
        # rollback path of an upgrade, which runs when something has already gone wrong.
        $pgStartOut = Join-Path $data 'logs\upgrade-pg-start.out.log'
        $pgStartErr = Join-Path $data 'logs\upgrade-pg-start.err.log'
        $pgStart = Start-Process -FilePath $pgCtl -ArgumentList @('-D', $pgData, '-w', '-t', '90', 'start', '-l', $pgLog) `
            -WindowStyle Hidden -PassThru -RedirectStandardOutput $pgStartOut -RedirectStandardError $pgStartErr
        $null = $pgStart.WaitForExit(180000)
    }
    # The record is cleared once the restore has been attempted, so the watchdog
    # does not start a second API on top of the one just brought back. If nothing
    # was running, there is nothing to clear and nothing to resume.
    $stillDown = @()
    if (@($Stopped.api).Count -gt 0) {
        $deadline = (Get-Date).AddSeconds(90)
        while ((Get-Date) -lt $deadline -and (Get-ApiProcesses).Count -eq 0) { Start-Sleep -Milliseconds 500 }
        if ((Get-ApiProcesses).Count -eq 0) { $stillDown += 'the API did not come back' }
    }
    if ($stillDown.Count -eq 0) {
        Remove-Item -LiteralPath $resumePath -Force -ErrorAction SilentlyContinue
        Write-Status 'put back what was stopped; the record is cleared'
    }
    else {
        Write-Status ('the record is kept for the watchdog: ' + ($stillDown -join '; '))
    }
}

# ------------------------------------------------------------------ stop ------

if ($Phase -eq 'stop') {
    $apis = Get-ApiProcesses
    $apps = Get-AppProcesses
    $cluster = Test-ClusterRunning

    if ($apis.Count -eq 0 -and $apps.Count -eq 0 -and -not $cluster) {
        Write-Status 'nothing was running; nothing to stop'
        if (Test-Path -LiteralPath $resumePath) {
            Remove-Item -LiteralPath $resumePath -Force -ErrorAction SilentlyContinue
        }
        exit 0
    }

    $record = [ordered]@{
        recorded_at = (Get-Date).ToString('o')
        cluster     = [bool]$cluster
        app         = @($apps | ForEach-Object { [ordered]@{ pid = $_.Id; path = $_.Path } })
        api         = @($apis | ForEach-Object { Get-RestartRecord -ProcessId $_.ProcessId })
    }
    ($record | ConvertTo-Json -Depth 5) | Set-Content -LiteralPath $resumePath -Encoding UTF8
    Write-Status ("recorded app={0} api={1} cluster={2} - this is what has to come back" -f `
            @($record.app).Count, @($record.api).Count, $record.cluster)

    # A watchdog, not an NSIS callback: MUI defines .onUserAbort itself, so the
    # installer cannot hook a cancel. This process waits for the installer to exit
    # and, if the resume has not run by then (a cancel, a crash, a kill), runs it.
    # On the success path customInstall has already resumed and deleted the file, so
    # this does nothing. It is bounded and it never outlives the install by long.
    $installerPid = 0
    try {
        $self = Get-CimInstance Win32_Process -Filter "ProcessId=$PID" -ErrorAction Stop
        $installerPid = [int]$self.ParentProcessId
    }
    catch { }
    if ($installerPid -gt 0) {
        try {
            Start-Process -FilePath 'powershell.exe' -WindowStyle Hidden -ArgumentList @(
                '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $PSCommandPath,
                '-Phase', 'watch', '-InstallerPid', "$installerPid"
            ) | Out-Null
            Write-Status ("watchdog started for installer pid {0}" -f $installerPid)
        }
        catch {
            Write-Status ("could not start the watchdog: {0}" -f $_.Exception.Message)
        }
    }

    $stopped = [ordered]@{ api = @(); app = @(); cluster = $false }

    # The app spawns a watchdog (resources\watchdog.ps1) whose job is to clean the
    # whole tree the moment the app process dies. Left running it races the sweep and
    # wins, and then "nothing is left running" would be the watchdog's doing, not the
    # sweep's - a test that passes for the wrong reason. It is powershell.exe, so its
    # path says nothing about where it belongs: it is found by its command line
    # pointing into the install folder and naming the watchdog.
    $watchdogs = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
            $_.ProcessId -ne $PID -and $_.CommandLine -and
            $_.CommandLine.IndexOf($installRoot, [System.StringComparison]::OrdinalIgnoreCase) -ge 0 -and
            $_.CommandLine.IndexOf('watchdog', [System.StringComparison]::OrdinalIgnoreCase) -ge 0
        })
    foreach ($watchdog in $watchdogs) {
        Write-Status ("stopping the app watchdog first, pid {0}, so the sweep is what clears the tree" -f $watchdog.ProcessId)
        Stop-Process -Id $watchdog.ProcessId -Force -ErrorAction SilentlyContinue
        if (-not (Wait-ProcessGone -ProcessId $watchdog.ProcessId -Seconds 30)) {
            Write-Status ("the app watchdog pid {0} will not stop" -f $watchdog.ProcessId)
            exit 6
        }
    }

    # The app first: it supervises the API and would put it back.
    foreach ($app in $apps) {
        $appRecord = [ordered]@{ pid = $app.Id; path = $app.Path }
        Stop-Process -Id $app.Id -Force -ErrorAction SilentlyContinue
        if (-not (Wait-ProcessGone -ProcessId $app.Id -Seconds 60)) {
            Write-Status ("PharmaOS.exe pid {0} will not stop" -f $app.Id)
            Restore-Stopped $stopped
            exit 2
        }
        $stopped.app += $appRecord
        Write-Status ("stopped PharmaOS.exe pid {0}" -f $app.Id)
    }

    # The API may have gone down with the app. Recording an API that the app would
    # start again would start a second one, so the list is rewritten to what is
    # still alive, and only that is stopped and restarted.
    $survivors = @(Get-ApiProcesses)
    if (@($survivors).Count -ne @($apis).Count) {
        $record.api = @($survivors | ForEach-Object { Get-RestartRecord -ProcessId $_.ProcessId })
        ($record | ConvertTo-Json -Depth 5) | Set-Content -LiteralPath $resumePath -Encoding UTF8
        Write-Status ("the app took {0} API process(es) with it; {1} still running" -f `
                (@($apis).Count - @($survivors).Count), @($survivors).Count)
    }

    foreach ($api in $survivors) {
        $apiRecord = Get-RestartRecord -ProcessId $api.ProcessId
        Stop-Process -Id $api.ProcessId -Force -ErrorAction SilentlyContinue
        if (-not (Wait-ProcessGone -ProcessId $api.ProcessId -Seconds 60)) {
            Write-Status ("pharmaos-api.exe pid {0} will not stop" -f $api.ProcessId)
            Restore-Stopped $stopped
            exit 3
        }
        $stopped.api += $apiRecord
        Write-Status ("stopped pharmaos-api.exe pid {0}" -f $api.ProcessId)
    }

    if ($cluster) {
        if (-not (Test-Path -LiteralPath $pgCtl)) {
            Write-Status ("the cluster is running but pg_ctl is not at {0}" -f $pgCtl)
            Restore-Stopped $stopped
            exit 4
        }
        & $pgCtl -D $pgData -w -t 60 stop -m fast
        $pgCode = $LASTEXITCODE
        $deadline = (Get-Date).AddSeconds(60)
        while ((Get-Date) -lt $deadline -and (Test-ClusterRunning)) { Start-Sleep -Milliseconds 250 }
        if (Test-ClusterRunning) {
            Write-Status ("postgres will not stop (pg_ctl exit {0}); postmaster.pid is still there" -f $pgCode)
            Restore-Stopped $stopped
            exit 5
        }
        $stopped.cluster = $true
        Write-Status ("stopped the cluster (pg_ctl exit {0})" -f $pgCode)
    }

    # Anything left running out of the install folder - the web server the app
    # started as a child, a second API, a stray helper - locks the files the upgrade
    # has to replace. Not recorded for restart: the app starts its own web server
    # when it comes back, and starting an orphan that nobody owns would be worse.
    $leftovers = Get-ProcessesUnderInstallRoot
    if (@($leftovers).Count -gt 0) {
        Write-Status ("still running out of {0}: {1}" -f $installRoot, (@($leftovers | ForEach-Object {
                        "$($_.Name) pid $($_.ProcessId)" }) -join ', '))
        foreach ($process in $leftovers) {
            # Marked before it is stopped, so the log proves the sweep acted even if
            # something else finished the kill between these two lines.
            Write-Status ("sweeping {0} pid {1} out of the install folder" -f $process.Name, $process.ProcessId)
            Stop-Process -Id $process.ProcessId -Force -ErrorAction SilentlyContinue
            if (-not (Wait-ProcessGone -ProcessId $process.ProcessId -Seconds 60)) {
                Write-Status ("{0} pid {1} ({2}) will not stop" -f `
                        $process.Name, $process.ProcessId, $process.ExecutablePath)
                Restore-Stopped $stopped
                # 6, distinct from the app/API/cluster codes above: the log names which
                # process it was, and the installer still reports 3 (nothing written).
                exit 6
            }
            Write-Status ("stopped {0} pid {1} out of the install folder" -f $process.Name, $process.ProcessId)
        }
    }

    Write-Status 'stopped cleanly; the resume file says what has to come back'
    exit 0
}

# ----------------------------------------------------------------- watch ------

if ($Phase -eq 'watch') {
    # Wait for the installer, then put the product back if the install never did.
    if ($InstallerPid -le 0) { exit 0 }
    $deadline = (Get-Date).AddHours(4)
    while ((Get-Date) -lt $deadline -and (Get-Process -Id $InstallerPid -ErrorAction SilentlyContinue)) {
        Start-Sleep -Seconds 5
    }
    if (-not (Test-Path -LiteralPath $resumePath)) {
        Write-Status 'the install resumed the product itself; the watchdog has nothing to do'
        exit 0
    }
    Write-Status 'the installer exited without resuming; the watchdog is putting the product back'
    & $PSCommandPath -Phase resume
    exit $LASTEXITCODE
}

# ---------------------------------------------------------------- resume ------

if (-not (Test-Path -LiteralPath $resumePath)) {
    Write-Status 'nothing to resume'
    exit 0
}

# Claim it: customInstall and the abort handler both call this, and only one of
# them may start the product. The loser exits quietly.
try {
    if (Test-Path -LiteralPath $claimPath) { Remove-Item -LiteralPath $claimPath -Force -ErrorAction SilentlyContinue }
    Move-Item -LiteralPath $resumePath -Destination $claimPath -ErrorAction Stop
}
catch {
    Write-Status 'another resume already claimed the file; nothing to do'
    exit 0
}

$problems = @()
try {
    $record = Get-Content -LiteralPath $claimPath -Raw | ConvertFrom-Json

    if ($record.cluster) {
        if (-not (Test-Path -LiteralPath $pgCtl)) {
            $problems += "pg_ctl is not at $pgCtl"
        }
        elseif (Test-ClusterRunning) {
            Write-Status 'the cluster is already up'
        }
        else {
            # NOT "& $pgCtl ... | Out-Null". Piping a native command makes PowerShell
            # wait for everything holding the pipe, and pg_ctl start leaves the server
            # running through a cmd.exe that redirects into pg.log and never exits. On
            # run 49255482984 the process tree was installer -> resume -> cmd.exe ->
            # postgres.exe and the installer waited for it forever. Start it detached
            # and then ask the server whether it is up; the readiness answer is the
            # instrument, not the process.
            Start-Process -FilePath $pgCtl -WindowStyle Hidden -ArgumentList @(
                '-D', $pgData, '-w', '-t', '120', 'start', '-l', $pgLog
            ) | Out-Null
            $ready = $false
            $deadline = (Get-Date).AddSeconds(120)
            while ((Get-Date) -lt $deadline) {
                if (Test-PostgresReady) { $ready = $true; break }
                Start-Sleep -Milliseconds 500
            }
            if (-not $ready) {
                $problems += 'the cluster did not answer within 120 seconds of pg_ctl start'
            }
            else {
                Write-Status 'the cluster answered; pg_ctl start was left detached'
            }
        }
    }

    # If the APP was running, it starts its own API and web server when it comes
    # back, and restarting the recorded API as well would bind a second one to the
    # same port. The app is the unit of restart; its children are not.
    if (@($record.app).Count -gt 0) {
        if (@($record.api).Count -gt 0) {
            Write-Status 'the app starts its own API and web server; not starting them separately'
        }
    }
    else {
        foreach ($api in @($record.api)) {
            if (Start-RecordedProcess $api) {
                Write-Status ("started the API from {0}" -f $api.path)
            }
            else {
                $problems += "the API binary is gone: $($api.path)"
            }
        }
    }

    foreach ($app in @($record.app)) {
        if ($app.path -and (Test-Path -LiteralPath $app.path)) {
            Start-Process -FilePath $app.path | Out-Null
            Write-Status ("started {0}" -f $app.path)
        }
        else {
            $problems += "the app binary is gone: $($app.path)"
        }
    }

    if (@($record.api).Count -gt 0) {
        $deadline = (Get-Date).AddSeconds(120)
        while ((Get-Date) -lt $deadline -and (Get-ApiProcesses).Count -eq 0) { Start-Sleep -Milliseconds 500 }
        if ((Get-ApiProcesses).Count -eq 0) { $problems += 'pharmaos-api.exe did not come back' }
    }
}
catch {
    $problems += $_.Exception.Message
}

if ($problems.Count -gt 0) {
    Write-Status ('FAILED: ' + ($problems -join '; '))
    # Put the claim back so a later path can try again instead of losing the record.
    try { Move-Item -LiteralPath $claimPath -Destination $resumePath -Force -ErrorAction Stop } catch { }
    exit 6
}

Write-Status 'resumed: everything that was running before the install is running again'
Remove-Item -LiteralPath $claimPath -Force -ErrorAction SilentlyContinue
exit 0
