# installer/launch-rehearsal.ps1 - what a pharmacy does on day one, on a clean machine.
#
# Runs against the INSTALLED product (the artifact a pharmacy downloads), not a git
# checkout. Every step asserts something a person could check by hand; a step that
# cannot run throws with the response body instead of passing quietly.
#
# Steps: device provisioning -> licence -> branch -> users and roles -> catalogue
# import -> sale -> return -> receipt -> till close -> Z report -> backup -> restore
# into a fresh database -> the restored data is the data that was sold.
#
# Usage: powershell -ExecutionPolicy Bypass -File installer\launch-rehearsal.ps1
#   -ApiPort 18000 -PgPort 55433 -Clean

param(
    [int]$ApiPort = 18000,
    [int]$PgPort = 55433,
    [switch]$Clean,
    [string]$InstallerLog = "",
    [switch]$SelfTestTimeouts,
    [switch]$SelfTestLicenceBranches,
    # The product a pharmacist actually opens: the Electron app, the web server it
    # spawns as a child, and the UI on 127.0.0.1:3000. Every other check drives
    # pharmaos-api.exe directly.
    [switch]$SelfTestApp,
    # Path to the installer, for the reinstall check in step 2. Optional: without
    # it that check prints that it was skipped.
    [string]$InstallerSetup = "",
    # Where the product is installed. Empty means the shipping location,
    # %ProgramFiles%\PharmaOS. It exists so the rehearsal can be pointed at a
    # build on a machine that has one, without a build and without an install.
    [string]$InstallRoot = "",
    # DIAGNOSTIC ONLY. Steps 5 to 10 record a failure and carry on to the next step
    # instead of throwing at the first one, so one pass reports every defect between
    # the sale and the restore. This mode is not the gate: the strict run is. A step
    # whose output a later step needs is marked NOT RUN rather than attempted, so a
    # cascade cannot report a second, misleading failure.
    [switch]$CollectFailures
)

$ErrorActionPreference = "Stop"
$Transcript = Join-Path $env:TEMP "launch-rehearsal.txt"
# A self-test is not the rehearsal: it must not leave a file where the collect step
# would read one as the rehearsal's transcript.
if (-not ($SelfTestTimeouts -or $SelfTestLicenceBranches)) {
    Start-Transcript -Path $Transcript -Force | Out-Null
}

$PassedSteps = New-Object 'System.Collections.Generic.List[int]'
$UnprovenSteps = New-Object 'System.Collections.Generic.List[int]'
# Collecting mode only: a step that failed, and a step that was never attempted
# because something it needs did not run. Both count towards the order check so a
# later Pass-Step still lands on its own index.
$FailedSteps = New-Object 'System.Collections.Generic.List[int]'
$NotRunSteps = New-Object 'System.Collections.Generic.List[int]'
$StepFailures = @{}
$StepSkips = @{}
# The check being made right now, and any cleanup that failed. Both exist so a failed run can say
# WHICH CHECK it died on and whether its own cleanup also broke - two facts the transcript could not
# state on 51398973503, where step 1 printed ten OK lines, no failing check, and a verdict.
$CurrentCheck = $null
$CleanupFailures = @()
# Set when the run cannot measure the steps behind the one it is in, with the reason. A run that stops
# for a stated reason is not a red run and not a green one, and the summary has to say which.
$StoppedFor = $null
$ExpectedSteps = 11
$CurrentStep = 'rehearsal startup'
$StepIndex = -1
$StepStartedAt = $null
$RunStartedAt = Get-Date
$RunCompleted = $false
$FailureDetail = 'pipeline stopped before the current step completed'

function Step([int]$Index, [string]$Name) {
    # Elapsed since the previous step boundary, printed with the step, so a local
    # iteration reports what each step costs instead of leaving it to be guessed.
    if ($null -ne $script:StepStartedAt) {
        $took = [math]::Round(((Get-Date) - $script:StepStartedAt).TotalSeconds, 1)
        Write-Host "  (previous step took ${took}s)"
    }
    $script:StepStartedAt = Get-Date
    $script:StepIndex = $Index
    $script:CurrentStep = "$Index. $Name"
    $left = Get-RehearsalBudgetSeconds
    Write-Host "`n=== $script:CurrentStep === ($left seconds of budget left)" -ForegroundColor Cyan
}
function Pass-Step {
    if ($script:StepIndex -ne ($PassedSteps.Count + $UnprovenSteps.Count + $FailedSteps.Count + $NotRunSteps.Count)) {
        throw 'Rehearsal step completed out of order'
    }
    $PassedSteps.Add($script:StepIndex)
    Write-Host "  PASS STEP $script:CurrentStep" -ForegroundColor Green
}
function Mark-Unproven {
    # A step this run could not test. It is neither passed nor skipped: the summary
    # refuses to call the run a pass while one of these exists, because an unproven
    # step named as unproven is worth more than a green run that quietly omitted it.
    if ($script:StepIndex -ne ($PassedSteps.Count + $UnprovenSteps.Count + $FailedSteps.Count + $NotRunSteps.Count)) {
        throw 'Rehearsal step completed out of order'
    }
    $UnprovenSteps.Add($script:StepIndex)
    Write-Host "  UNPROVEN STEP $script:CurrentStep - NOT tested by this run" -ForegroundColor Yellow
}
function Fail-Step([string]$Detail) {
    # Collecting mode only. The step is recorded as failed and the run continues;
    # the index moves into FailedSteps so the next step's order check still holds.
    if ($script:StepIndex -ne ($PassedSteps.Count + $UnprovenSteps.Count + $FailedSteps.Count + $NotRunSteps.Count)) {
        throw 'Rehearsal step completed out of order'
    }
    $FailedSteps.Add($script:StepIndex)
    $StepFailures[$script:StepIndex] = $Detail
    Write-Host "  FAIL STEP $($script:CurrentStep)" -ForegroundColor Red
    Write-Host "    $Detail" -ForegroundColor Red
}
function Skip-Step([string]$Reason) {
    # Collecting mode only. This step needed the output of one that did not run, so
    # attempting it would report a second failure that is really the first one.
    if ($script:StepIndex -ne ($PassedSteps.Count + $UnprovenSteps.Count + $FailedSteps.Count + $NotRunSteps.Count)) {
        throw 'Rehearsal step completed out of order'
    }
    $NotRunSteps.Add($script:StepIndex)
    $StepSkips[$script:StepIndex] = $Reason
    Write-Host "  NOT RUN STEP $($script:CurrentStep) - $Reason" -ForegroundColor Yellow
}
function Get-StepPrereqFailure([int[]]$Needs) {
    # $null when every step this one needs produced its output, else the reason.
    foreach ($n in $Needs) {
        if ($FailedSteps -contains $n) { return "step $n failed" }
        if ($NotRunSteps -contains $n) { return "step $n did not run" }
    }
    return $null
}
function Assert($Condition, [string]$Message) {
    # THE CONDITION IS UNTYPED ON PURPOSE, AND A BAD CALL NAMES ITS CALLER.
    #
    # It used to declare [bool]$Condition. Run 51398973503 step 1 handed it a string at line 1029 -
    # `Assert ($dataDir)`, a non-empty check written as a truthiness check - and the failure happened
    # in the PARAMETER BINDER, before this function ran. The transcript printed
    #   Cannot process argument transformation on parameter 'Condition' ...
    # with no call site, no message, and no way to tell which of the step's checks had failed, under a
    # verdict that read "rehearsal FAILED at 1". A run was spent finding a one-line defect.
    #
    # A parameter type is a claim about every caller, and nothing was checking that claim. This does,
    # at the call site, by name. So the next instance says "Assert at <file>:<line> was handed a
    # System.String" instead of a type error with no subject.
    $script:CurrentCheck = $Message
    $caller = 'an unnamed call site'
    try {
        $frames = Get-PSCallStack
        if ($frames.Count -ge 2) {
            $caller = "$($frames[1].ScriptName):$($frames[1].ScriptLineNumber)"
        }
    }
    catch { }

    $ok = $false
    if ($Condition -is [bool]) {
        $ok = $Condition
    }
    elseif ($Condition -is [string]) {
        throw "Assert at $caller was handed a System.String ('$Condition'), which this function will not read as true or false. A non-empty check on a string is Assert ([bool]`$x) or Assert (-not [string]::IsNullOrWhiteSpace(`$x)). The check it was trying to make: $Message"
    }
    elseif ($null -eq $Condition) {
        $ok = $false
    }
    elseif ($Condition -is [int] -or $Condition -is [long] -or $Condition -is [double]) {
        $ok = ($Condition -ne 0)
    }
    else {
        throw "Assert at $caller was handed a $($Condition.GetType().FullName), which is neither a boolean nor a number, so it cannot be tested. The check it was trying to make: $Message"
    }

    if (-not $ok) { throw "Assertion failed: $Message" }
    Write-Host "  OK   $Message" -ForegroundColor Green
}

function Get-RehearsalBudgetSeconds {
    # The remaining rehearsal budget in whole seconds. One deadline for the whole
    # run, checked between steps and used to clamp every long call, so a slow step
    # fails inside the script naming the step it ran out at, instead of being
    # killed from outside by the workflow's step cap - a killed job says far less.
    $left = [int][math]::Floor(($script:RehearsalDeadline - (Get-Date)).TotalSeconds)
    if ($left -lt 1) {
        throw "the rehearsal exceeded its budget of $script:RehearsalBudgetSeconds seconds at $script:CurrentStep"
    }
    return $left
}

function Invoke-NativeCapped {
    # Every native call gets a timeout. A native child with none is a job that hangs
    # until a workflow cap kills it: run 49165808121 spent 29 minutes in step 3
    # because bootstrap-admin had no password to read and waited on a console that
    # cannot answer. A timed-out call would have said so in two minutes.
    #
    # It returns the exit code and both streams instead of throwing on a non-zero
    # exit, so a caller that legitimately sees 0 or 1 (device-init, bootstrap-admin)
    # can assert the end state rather than the exit code.
    param(
        [Parameter(Mandatory)][string]$Executable,
        [string]$Arguments = '',
        [Parameter(Mandatory)][string]$Operation,
        [ValidateRange(1, 3600)][int]$TimeoutSeconds = 120,
        [switch]$NoBudget
    )
    if (-not $NoBudget) {
        $left = Get-RehearsalBudgetSeconds
        if ($left -lt $TimeoutSeconds) {
            Write-Host "  NOTE $Operation capped at the remaining budget ($left seconds, asked for $TimeoutSeconds)"
            $TimeoutSeconds = $left
        }
    }
    New-Item -ItemType Directory -Force -Path (Join-Path $DataDir 'logs') | Out-Null
    $stdout = Join-Path $DataDir "logs\rehearsal-$Operation.stdout.log"
    $stderr = Join-Path $DataDir "logs\rehearsal-$Operation.stderr.log"
    Write-Host "  WAIT $Operation (up to $TimeoutSeconds seconds; stdout: $stdout; stderr: $stderr)"
    $process = Start-Process -FilePath $Executable -ArgumentList $Arguments -PassThru `
        -RedirectStandardOutput $stdout -RedirectStandardError $stderr
    $exitCode = $null
    try {
        if (-not $process.WaitForExit($TimeoutSeconds * 1000)) {
            throw "$Operation timed out after $TimeoutSeconds seconds; see $stdout and $stderr"
        }
        $exitCode = $process.ExitCode
    }
    finally {
        try { if (-not $process.HasExited) { $process.Kill() } }
        catch { Write-Warning "Could not stop ${Operation}: $($_.Exception.Message)" }
        finally { $process.Dispose() }
    }
    return [pscustomobject]@{
        ExitCode = $exitCode
        Stdout   = if (Test-Path -LiteralPath $stdout) { [string](Get-Content -LiteralPath $stdout -Raw) } else { '' }
        Stderr   = if (Test-Path -LiteralPath $stderr) { [string](Get-Content -LiteralPath $stderr -Raw) } else { '' }
    }
}

function Invoke-RehearsalProcess {
    param(
        [string]$Executable,
        [string]$Arguments,
        [string]$Operation,
        [ValidateRange(1, 3600)][int]$TimeoutSeconds
    )
    $stdout = Join-Path $DataDir "logs\rehearsal-$Operation.stdout.log"
    $stderr = Join-Path $DataDir "logs\rehearsal-$Operation.stderr.log"
    $left = Get-RehearsalBudgetSeconds
    if ($left -lt $TimeoutSeconds) {
        Write-Host "  NOTE $Operation capped at the remaining budget ($left seconds, asked for $TimeoutSeconds)"
        $TimeoutSeconds = $left
    }
    Write-Host "  WAIT $Operation ($TimeoutSeconds seconds; stdout: $stdout; stderr: $stderr)"
    # Wait for the command itself, not EOF on a PowerShell pipeline that its
    # long-lived server child could keep open. Give native output its own files.
    $process = Start-Process -FilePath $Executable -ArgumentList $Arguments -PassThru `
        -RedirectStandardOutput $stdout -RedirectStandardError $stderr
    try {
        if (-not $process.WaitForExit($TimeoutSeconds * 1000)) {
            throw "$Operation timed out after $TimeoutSeconds seconds; see $stdout and $stderr"
        }
        if ($process.ExitCode -ne 0) {
            throw "$Operation exited $($process.ExitCode); see $stdout and $stderr"
        }
    }
    finally {
        try {
            if (-not $process.HasExited) { $process.Kill() }
        }
        catch { Write-Warning "Could not stop ${Operation}: $($_.Exception.Message)" }
        finally {
            $process.Dispose()
            if ($Operation -eq 'hwid' -and (Test-Path -LiteralPath $stderr)) {
                Get-Content -LiteralPath $stderr | ForEach-Object { Write-Host "  hwid stderr: $_" }
            }
        }
    }
}

function Start-DeviceApi {
    # The rehearsal is the only thing that drives the product without the
    # desktop orchestrator, so it has to start the API itself. Nothing did: the
    # first call that needs a server is the licence activation in step 2, and it
    # hit a closed port on every machine.
    #
    # A tiny .cmd launcher sidesteps BOTH PowerShell re-quoting AND cmd /c
    # nested-quote stripping (each mangled the command line differently).
    # The env lines are not decoration: Win32_Process.Create runs the child in
    # the WMI provider's environment, not this process's, so API_PORT has to be
    # set inside the launcher. Without it uvicorn binds the settings default
    # (8000) and every call below still fails, on a port nothing listens on.
    $launcher = Join-Path $DataDir "run-api.cmd"
    $launcherLines = @(
        "@echo off",
        "set `"PHARMAOS_ENV=production`"",
        "set `"PROGRAMDATA=$env:PROGRAMDATA`"",
        "set `"PG_BIN_DIR=$PgBin`"",
        "set `"DB_PORT=$PgPort`"",
        "set `"API_PORT=$ApiPort`"",
        "`"$ApiExe`" >> `"$ApiLog`" 2>&1"
    )
    Set-Content -Path $launcher -Value ($launcherLines -join [Environment]::NewLine) -Encoding ASCII
    $cmdLine = "cmd.exe /c `"$launcher`""
    $result = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
        CommandLine = $cmdLine
        CurrentDirectory = $DataDir
    }
    if ($result.ReturnValue -ne 0) { throw "API launch failed (WMI rc=$($result.ReturnValue))" }
    Write-Host "  OK   started the API from $ApiExe (log: $ApiLog)"
}

# --------------------------------------------------------------- API calls --
# Every API call in this rehearsal goes through Invoke-Api, so a call that does
# not succeed always reports the response body. Run 49214448445 died at step 4
# with nothing in the log but "Response status code does not indicate success:
# 422 (Unprocessable Entity)". The body said which columns the file was missing,
# and the harness had thrown it away: a status without its body costs a run to
# learn one sentence.
class ApiCallException : System.Exception {
    [int]$StatusCode
    [string]$ResponseBody
    [string]$Request
    ApiCallException([string]$Message, [int]$Status, [string]$Body, [string]$Request)
        : base($Message) {
        $this.StatusCode = $Status
        $this.ResponseBody = $Body
        $this.Request = $Request
    }
}

function Invoke-Api {
    param(
        [Parameter(Mandatory = $true)][string]$Uri,
        [string]$Method = 'Get',
        [hashtable]$Form,
        [string]$Body,
        [string]$ContentType,
        [string]$InFile,
        [int]$TimeoutSec = 60,
        $Headers = $null,
        $WebSession = $null,
        # Assigns the session object to this name in the caller's scope, the way
        # -SessionVariable does. The login call is the one that needs it.
        [string]$SessionVariable = '',
        # The raw response (status code + body) instead of parsed JSON: for the
        # calls whose body is a file or HTML.
        [switch]$Raw,
        # The readiness loop retries by design and takes the message only, so a
        # 90-second wait does not print the same body on every attempt.
        [switch]$Quiet,
        # Every endpoint that posts money or stock refuses a request without one
        # (E-IDM-001, services/idempotency.py: no key at all -> 400, not guessed at).
        # The rehearsal is a till, so it sends a fresh key on every mutating call,
        # exactly as the product's own POS does. Run 49274857233 died at step 5 with
        # "An Idempotency-Key header is required for this request" - the body the
        # harness now prints is what named it.
        [string]$IdempotencyKey = ''
    )
    $call = @{ Uri = $Uri; Method = $Method; TimeoutSec = $TimeoutSec }
    if ($Headers) { $call.Headers = $Headers } elseif ($script:Headers) { $call.Headers = $script:Headers }
    if ($WebSession) { $call.WebSession = $WebSession } elseif ($script:web) { $call.WebSession = $script:web }
    if ($PSBoundParameters.ContainsKey('Form')) { $call.Form = $Form }
    if ($PSBoundParameters.ContainsKey('Body')) { $call.Body = $Body }
    if ($ContentType) { $call.ContentType = $ContentType }
    if ($InFile) { $call.InFile = $InFile }
    if ($Raw) { $call.UseBasicParsing = $true }
    if (-not $IdempotencyKey -and $Method -in @('Post', 'Put', 'Patch')) {
        $IdempotencyKey = [guid]::NewGuid().ToString()
    }
    if ($IdempotencyKey) {
        # A copy, not the script's $Headers: mutating the shared hashtable would
        # carry one call's key into the next one.
        $headers = @{}
        if ($call.ContainsKey('Headers')) {
            foreach ($name in $call.Headers.Keys) { $headers[$name] = $call.Headers[$name] }
        }
        $headers['idempotency-key'] = $IdempotencyKey
        $call.Headers = $headers
    }
    # -SessionVariable and -WebSession are mutually exclusive on the cmdlet, so the
    # session is only captured on a call that is not already carrying one.
    if (-not $call.ContainsKey('WebSession') -and $SessionVariable) {
        $call.SessionVariable = 'apiSession'
    }
    $apiSession = $null
    # THE CALL IS THE SUBJECT OF A FAILURE, so it is recorded before it is made and updated with its
    # outcome. Without this, "the last check attempted" named the last Assert that PASSED - the branch
    # assertion - while the run had actually died in a login call, which points a reader at something
    # that worked.
    $script:CurrentCheck = "$Method $Uri"
    try {
        $response = if ($Raw) { Invoke-WebRequest @call } else { Invoke-RestMethod @call }
    }
    catch {
        $status = 0
        try { $status = [int]$_.Exception.Response.StatusCode } catch { $status = 0 }
        $responseBody = $_.Exception.Message
        if ($_.ErrorDetails -and $_.ErrorDetails.Message) { $responseBody = $_.ErrorDetails.Message }
        $label = "$Method $Uri"
        if (-not $Quiet) {
            Write-Host "  FAIL $label -> HTTP $status" -ForegroundColor Red
            Write-Host "  BODY $responseBody" -ForegroundColor Red
        }
        $shortBody = $responseBody
        if ($shortBody.Length -gt 500) { $shortBody = $shortBody.Substring(0, 500) + '...' }
        $errorCode = ''
        try {
            $parsed = $responseBody | ConvertFrom-Json
            if ($parsed.error.code) { $errorCode = " $($parsed.error.code)" }
        }
        catch { }
        $script:CurrentCheck = "$Method $Uri returned HTTP $status$errorCode"
        throw [ApiCallException]::new(
            "HTTP $status from $label - body: $shortBody", $status, $responseBody, $label)
    }
    if ($SessionVariable -and $apiSession) {
        Set-Variable -Name $SessionVariable -Value $apiSession -Scope 1
    }
    return $response
}

function Assert-ImportElapsed([double]$Seconds, [int]$Rows, [double]$BudgetSeconds) {
    # The number that matters is what a pharmacy would wait through, so it is
    # asserted rather than printed and hoped over: 33,374 rows in 600 seconds is
    # 18 ms a row, and slower than that is a finding, not a pass.
    if ($Rows -le 0) { throw 'no rows were imported, so there is no rate to judge' }
    if ($Seconds -gt $BudgetSeconds) {
        $perThousand = [math]::Round(($Seconds / $Rows) * 1000, 1)
        throw ("the {0}-row import took {1}s, over the {2}s budget ({3}s per 1000 rows)" -f `
                $Rows, $Seconds, $BudgetSeconds, $perThousand)
    }
}

function Assert-RejectionsReported($Rejected, [int]$Expected) {
    # "It reports what it rejected and why" is two assertions, not one: the count,
    # and a reason on every row. A response with the right count and empty reasons
    # would pass a count-only check and tell an operator nothing.
    $list = @($Rejected)
    if ($list.Count -ne $Expected) {
        throw "expected $Expected rejected rows, got $($list.Count)"
    }
    foreach ($row in $list) {
        if (@($row.reasons).Count -eq 0) { throw "row $($row.row) was rejected with no reason" }
    }
}

function Assert-SameLicence($Before, $After) {
    # "The same licence survived" has to mean something a wiped licence cannot
    # satisfy. GET /license/status never returns a license_id (public_view in
    # licensing/runtime.py keeps it off the authenticated surface), so the identity
    # is what the device does report: active, the same valid_until, the same hwid.
    # A wiped device answers unlicensed with a null valid_until, which every line
    # here rejects - the version that compared license_id on both sides compared
    # two nulls and would have passed on a wiped licence.
    if ($null -eq $Before -or $null -eq $After) { throw 'licence status missing on one side' }
    if ($After.status -ne 'active') { throw "the device reports the licence '$($After.status)', not active" }
    if ("$($After.valid_until)" -ne "$($Before.valid_until)") {
        throw "the licence is not the same one: valid_until $($Before.valid_until) -> $($After.valid_until)"
    }
    if ("$($After.hwid)" -ne "$($Before.hwid)") {
        throw "the licence is bound to a different device: hwid $($Before.hwid) -> $($After.hwid)"
    }
}

function Wait-ForApi {
    param([string]$Path = "/api/v1/health", [int]$TimeoutSeconds = 90)
    # A launch is not a listening socket: uvicorn needs a moment to bind, and a
    # request made too early fails exactly like a broken build would, with a
    # message that says nothing about the cause.
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    $lastError = "no attempt completed"
    while ((Get-Date) -lt $deadline) {
        try {
            $resp = Invoke-Api -Raw -Quiet -Uri "$ApiUrl$Path" -TimeoutSec 3
            if ($resp.StatusCode -eq 200) { return }
            $lastError = "HTTP $($resp.StatusCode)"
        }
        catch { $lastError = $_.Exception.Message }
        Start-Sleep -Milliseconds 500
    }
    throw "the API did not answer $ApiUrl$Path within $TimeoutSeconds seconds (last error: $lastError); see $ApiLog"
}


if ($SelfTestTimeouts) {
    # Proves, on the platform that actually runs the rehearsal, that a native call
    # which never returns is cut at its cap instead of being waited on. The
    # 29-minute silence on run 49165808121 was a native call nothing could
    # interrupt, and a Linux harness cannot show how this platform's process
    # handling behaves - which is exactly the difference that only shows up here.
    # Two halves: a child that provably sleeps, and a real product command aimed at
    # an address that cannot answer. Both must come back bounded.
    $DataDir = Join-Path $env:ProgramData "PharmaOS"
    $RehearsalBudgetSeconds = 600
    $script:RehearsalDeadline = (Get-Date).AddSeconds($RehearsalBudgetSeconds)
    $script:CurrentStep = 'native timeout self-test'
    $failed = 0

    $pwshPath = (Get-Process -Id $PID).Path
    $started = Get-Date
    $cut = $false
    try {
        Invoke-NativeCapped -Executable $pwshPath `
            -Arguments '-NoProfile -NonInteractive -Command "Start-Sleep -Seconds 60"' `
            -Operation 'selftest-sleep' -TimeoutSeconds 5 | Out-Null
    }
    catch {
        if ($_.Exception.Message -match 'timed out after 5 seconds') { $cut = $true }
        else { Write-Host "  FAIL the 60-second child failed for another reason: $($_.Exception.Message)" -ForegroundColor Red; $failed++ }
    }
    $elapsed = [math]::Round(((Get-Date) - $started).TotalSeconds, 1)
    if ($cut) {
        if ($elapsed -gt 30) {
            Write-Host "  FAIL the timeout took $elapsed seconds to bite" -ForegroundColor Red
            $failed++
        }
        else {
            Write-Host "  OK   a native child that never returns is cut at 5 seconds (took $elapsed s)" -ForegroundColor Green
        }
    }
    elseif (-not $failed) {
        Write-Host "  FAIL the 60-second child returned instead of being cut at 5 seconds" -ForegroundColor Red
        $failed++
    }

    $programFilesRoot = $env:ProgramFiles
    if (-not $programFilesRoot) { $programFilesRoot = 'C:\Program Files' }
    $installedApi = [System.IO.Path]::Combine(
        $programFilesRoot, 'PharmaOS', 'resources', 'api', 'pharmaos-api.exe')
    $apiPresent = $false
    try { $apiPresent = Test-Path -LiteralPath $installedApi } catch { $apiPresent = $false }
    if ($apiPresent) {
        $started = Get-Date
        $bounded = $true
        $how = 'returned'
        try {
            Invoke-NativeCapped -Executable $installedApi `
                -Arguments 'migrate --database-url postgresql://192.0.2.1:5432/pharmaos_selftest' `
                -Operation 'selftest-unreachable' -TimeoutSeconds 5 | Out-Null
        }
        catch {
            if ($_.Exception.Message -match 'timed out after 5 seconds') { $how = 'timed out' }
            else { $how = "failed fast: $($_.Exception.Message)" }
        }
        $elapsed = [math]::Round(((Get-Date) - $started).TotalSeconds, 1)
        if ($elapsed -gt 60) { $bounded = $false }
        if ($bounded) {
            Write-Host "  OK   a product command against an unreachable database came back in $elapsed s ($how)" -ForegroundColor Green
        }
        else {
            Write-Host "  FAIL the unreachable-database call was not bounded ($elapsed s)" -ForegroundColor Red
            $failed++
        }
    }
    else {
        Write-Host "  SKIP the installed product is not present, so the unreachable-database half did not run" -ForegroundColor Yellow
    }

    if ($failed -gt 0) { Write-Host "=== native timeout self-test FAILED ($failed)" -ForegroundColor Red; exit 1 }
    Write-Host "=== native timeout self-test passed ===" -ForegroundColor Green
    exit 0
}

if ($SelfTestLicenceBranches) {
    # Step 2 has two branches and a run only ever takes one of them. The branch that
    # runs when no licence is handed in had never executed anywhere until run
    # 49179536084 reached it, and it threw: a Write-Host string was never closed, so
    # the fifteen lines after it became part of that string and the statement died
    # on 'kid=$($licence.kid)'. That is the branch written to be the safe one. A
    # branch nothing executes is a branch nothing tests.
    #
    # This executes BOTH branches from the text of this file - the lines are cut out
    # between two markers, not copied, so an edit to step 2 is an edit to what runs
    # here. If the markers ever go, this fails loudly instead of proving nothing.
    #
    # It also parses every script in this directory and fails on any quoted string
    # that runs past the end of its line, because PowerShell allows that and it
    # silently eats the code after it. Here-strings are exempt; they are meant to
    # span lines.
    $failed = 0
    $scriptPath = $PSCommandPath
    if (-not $scriptPath) { $scriptPath = $MyInvocation.MyCommand.Path }

    $scripts = @(Get-ChildItem -LiteralPath $PSScriptRoot -Filter *.ps1 -File -ErrorAction SilentlyContinue |
        Sort-Object Name)
    if ($scripts.Count -eq 0) {
        Write-Host "  FAIL no scripts found in $PSScriptRoot" -ForegroundColor Red
        $failed++
    }
    $stringsChecked = 0
    foreach ($file in $scripts) {
        $tokens = $null
        $parseErrors = $null
        [void][System.Management.Automation.Language.Parser]::ParseFile(
            $file.FullName, [ref]$tokens, [ref]$parseErrors)
        foreach ($parseError in $parseErrors) {
            Write-Host "  FAIL $($file.Name):$($parseError.Extent.StartLineNumber): $($parseError.Message)" -ForegroundColor Red
            $failed++
        }
        foreach ($token in $tokens) {
            if ($token.Kind -ne 'StringExpandable' -and $token.Kind -ne 'StringLiteral') { continue }
            $stringsChecked++
            if ($token.Text -match "[`r`n]") {
                $firstLine = ($token.Text -split "[`r`n]")[0]
                Write-Host "  FAIL $($file.Name):$($token.Extent.StartLineNumber): a quoted string runs past the end of its line: $firstLine" -ForegroundColor Red
                $failed++
            }
        }
    }
    if ($failed -eq 0) {
        Write-Host "  OK   $stringsChecked quoted strings in $($scripts.Count) scripts, none spans a line" -ForegroundColor Green
    }

    # The markers are assembled from two pieces each so that this line does not
    # itself contain the text it searches for.
    $startMarker = '    Step 2 "licence' + ' activation'
    $endMarker = '    Step 3 "' + 'branch, users'
    $text = Get-Content -LiteralPath $scriptPath -Raw
    $start = $text.IndexOf($startMarker)
    $end = -1
    if ($start -ge 0) { $end = $text.IndexOf($endMarker, $start) }
    if ($start -lt 0 -or $end -lt 0) {
        Write-Host "  FAIL the step 2 markers are not in $scriptPath, so no branch was executed" -ForegroundColor Red
        exit 1
    }
    $fragment = $text.Substring($start, $end - $start)

    # The state step 2 expects to inherit from the steps before it.
    $selftestHwid = 'PHAR-ODFB-32M3-ZKHJ-4C7R'
    $DataDir = Join-Path ([System.IO.Path]::GetTempPath()) 'pharmaos-licence-selftest'
    New-Item -ItemType Directory -Force -Path $DataDir | Out-Null
    $ApiExe = 'pharmaos-api.exe'
    $ApiUrl = 'http://127.0.0.1:9'
    $RehearsalBudgetSeconds = 600
    $script:RehearsalDeadline = (Get-Date).AddSeconds($RehearsalBudgetSeconds)
    $script:printedLines = New-Object 'System.Collections.Generic.List[string]'
    $script:activated = $false

    # The product itself is not driven here: the two calls step 2 makes are
    # replaced. Everything else - every string, every assertion, the branch itself -
    # is the code that runs on the device.
    function Invoke-RehearsalProcess {
        param([string]$Executable, [string]$Arguments, [string]$Operation, [int]$TimeoutSeconds)
        # Step 0 makes this directory on a device; the self-test has no step 0.
        New-Item -ItemType Directory -Force -Path (Join-Path $DataDir 'logs') | Out-Null
        $path = Join-Path $DataDir "logs\rehearsal-$Operation.stdout.log"
        $document = [ordered]@{
            hwid = $selftestHwid
            sources_present = [ordered]@{
                baseboard = $true; processor = $true; disk = $true; machine_guid = $true
            }
        } | ConvertTo-Json -Depth 5
        [System.IO.File]::WriteAllText($path, $document, (New-Object System.Text.UTF8Encoding($false)))
    }
    # Stands in for the server, so it accepts the same call shape Invoke-Api
    # passes (a session variable, and the web path's status check). It answers
    # like a 200: an object, never a throw.
    function Invoke-RestMethod {
        param($Uri, $Method, $InFile, $ContentType, $TimeoutSec, $Headers, $WebSession,
            $Form, $Body, $SessionVariable, [switch]$Raw, [switch]$Quiet,
            [switch]$UseBasicParsing)
        $script:activated = $true
        return [pscustomobject]@{ data = [pscustomobject]@{ status = 'active' } }
    }
    function Write-Host {
        param(
            [Parameter(Position = 0, ValueFromRemainingArguments = $true)][object[]]$Message,
            [string]$ForegroundColor
        )
        $line = (@($Message) | ForEach-Object { "$_" }) -join ' '
        $script:printedLines.Add($line)
        Microsoft.PowerShell.Utility\Write-Host $line
    }

    $licenceJson = [ordered]@{
        format = 'pharmaos-license-v1'
        kid = 'selftest'
        payload = [ordered]@{
            schema_version = 1
            license_id = 'LIC-2026-999901'
            customer = 'DEV-ISSUED self-test'
            hwid = $selftestHwid
            issued_at = (Get-Date).ToUniversalTime().AddDays(-1).ToString('yyyy-MM-ddTHH:mm:ssZ')
            valid_until = (Get-Date).ToUniversalTime().AddDays(30).ToString('yyyy-MM-ddTHH:mm:ssZ')
            kind = 'subscription'
            features = @('pos', 'inventory', 'reports')
        }
        signature = 'c2VsZi10ZXN0'
    } | ConvertTo-Json -Depth 6
    $step = $null
    try { $step = [scriptblock]::Create($fragment) }
    catch {
        Write-Host "  FAIL step 2 does not parse as it stands: $($_.Exception.Message)" -ForegroundColor Red
        exit 1
    }

    function Reset-StepState {
        $PassedSteps.Clear()
        $UnprovenSteps.Clear()
        $PassedSteps.Add(0)
        $PassedSteps.Add(1)
        $script:StepIndex = 1
        $script:printedLines.Clear()
        $script:activated = $false
    }

    # Pass 1: no licence handed in. The branch prints the UNPROVEN line, marks step 2 UNPROVEN, and
    # then STOPS THE RUN ON PURPOSE - every step behind it needs an activated device, so scoring them
    # would report the product failing checks it never ran. This self-test used to assert the branch
    # "carried on", which was true before that stop was added; run 51655475556 failed here for exactly
    # that reason, and the instrument was measuring its own stale expectation rather than the branch.
    $env:PHARMAOS_REHEARSAL_LICENSE = ''
    Reset-StepState
    $before = $failed
    $threw = ''
    try { & $step } catch { $threw = $_.Exception.Message }
    $printedText = ($script:printedLines -join "`n")
    $stoppedDeliberately = $false
    if ($threw) {
        if ($threw -match [regex]::Escape('REHEARSAL_STOPPED_FOR_UNPROVEN_ACTIVATION')) {
            $stoppedDeliberately = $true
        }
        else {
            Write-Host "  FAIL the absent-licence branch threw something other than the deliberate stop: $threw" -ForegroundColor Red
            $failed++
        }
    }
    else {
        Write-Host "  FAIL the absent-licence branch carried on: every step behind it needs an activated device, so the run must stop here" -ForegroundColor Red
        $failed++
    }
    # What the branch printed before it stopped is asserted either way: the stop is not a licence to
    # skip the messages a reader depends on.
    if ($printedText -notmatch [regex]::Escape('device HWID: ' + $selftestHwid)) {
        Write-Host "  FAIL the absent-licence branch did not print the device HWID" -ForegroundColor Red
        $failed++
    }
    if ($printedText -notmatch [regex]::Escape('UNPROVEN licence activation: PHARMAOS_REHEARSAL_LICENSE is not set.')) {
        Write-Host "  FAIL the absent-licence branch did not print its UNPROVEN message" -ForegroundColor Red
        $failed++
    }
    if (-not $UnprovenSteps.Contains(2)) {
        Write-Host "  FAIL the absent-licence branch did not mark step 2 UNPROVEN" -ForegroundColor Red
        $failed++
    }
    if ($script:activated) {
        Write-Host "  FAIL the absent-licence branch called activation" -ForegroundColor Red
        $failed++
    }
    if ($stoppedDeliberately -and $failed -eq $before) {
        Write-Host "  OK   no licence: the UNPROVEN message printed, step 2 was marked UNPROVEN, and the run stopped on purpose" -ForegroundColor Green
    }

    # Pass 2: a licence handed in. The NOTE must print with the licence's own id and
    # kind in it, and the step must pass.
    $env:PHARMAOS_REHEARSAL_LICENSE = $licenceJson
    Reset-StepState
    $threw = ''
    try { & $step } catch { $threw = $_.Exception.Message }
    $printedText = ($script:printedLines -join "`n")
    $before = $failed
    if ($threw) {
        Write-Host "  FAIL the licensed branch threw: $threw" -ForegroundColor Red
        $failed++
    }
    else {
        if ($printedText -notmatch [regex]::Escape('NOTE this run activated a PRE-ISSUED DEV licence (LIC-2026-999901, subscription)')) {
            Write-Host "  FAIL the licensed branch did not print its NOTE with the licence id and kind" -ForegroundColor Red
            $failed++
        }
        if (-not $PassedSteps.Contains(2)) {
            Write-Host "  FAIL the licensed branch did not pass step 2" -ForegroundColor Red
            $failed++
        }
        if (-not $script:activated) {
            Write-Host "  FAIL the licensed branch never called activation" -ForegroundColor Red
            $failed++
        }
    }
    if ($failed -eq $before -and -not $threw) {
        Write-Host "  OK   a licence: the NOTE printed with its id and kind, and the step passed" -ForegroundColor Green
    }
    $env:PHARMAOS_REHEARSAL_LICENSE = ''

    if ($failed -gt 0) {
        Write-Host "=== licence branch self-test FAILED ($failed)" -ForegroundColor Red
        exit 1
    }
    Write-Host "=== licence branch self-test passed ===" -ForegroundColor Green
    exit 0
}

if ($SelfTestApp) {
    # WHAT THIS PROVES AND WHY IT IS SEPARATE
    # Every run so far starts pharmaos-api.exe directly. The Electron app - the
    # window a pharmacist double-clicks - and the web server it spawns as a child
    # (resources\web\node.exe on 127.0.0.1:3000, orchestrator.ts WEB_PORT) have never
    # been launched by any check. It also gives the install-folder sweep its real
    # subject: that node.exe child is the process that keeps the folder locked when a
    # pharmacy upgrades with the app open, which is what the sweep was written for.
    $script:CurrentStep = 'app self-test'
    $failed = 0
    $appLogDir = Join-Path $env:ProgramData 'PharmaOS\logs'
    $productRoot = $env:ProgramW6432
    if (-not $productRoot) { $productRoot = $env:PROGRAMFILES }
    $installRoot = (Join-Path $productRoot 'PharmaOS').TrimEnd('\') + '\'
    $appExe = Join-Path $installRoot 'PharmaOS.exe'
    $upgradeScript = Join-Path $installRoot 'resources\upgrade-process.ps1'
    $upgradeStatus = Join-Path $appLogDir 'upgrade-status.txt'

    function Get-UnderInstallRoot {
        @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
                $_.ProcessId -ne $PID -and $_.ExecutablePath -and
                $_.ExecutablePath.StartsWith($installRoot, [System.StringComparison]::OrdinalIgnoreCase)
            })
    }
    function Show-AppLogs {
        foreach ($name in @('app.log', 'api.log', 'web.log')) {
            $file = Join-Path $appLogDir $name
            if (Test-Path -LiteralPath $file) {
                Write-Host "  === $name (last 15 lines)"
                Get-Content -LiteralPath $file -ErrorAction SilentlyContinue |
                    Select-Object -Last 15 | ForEach-Object { Write-Host "  | $_" }
            }
            else { Write-Host "  ($name is absent)" }
        }
    }
    function Wait-Ui([int]$Seconds) {
        $deadline = (Get-Date).AddSeconds($Seconds)
        while ((Get-Date) -lt $deadline) {
            try {
                $response = Invoke-WebRequest -Uri 'http://127.0.0.1:3000/' -UseBasicParsing -TimeoutSec 5
                if ($response.StatusCode -eq 200) { return $response }
            }
            catch { }
            Start-Sleep -Milliseconds 500
        }
        return $null
    }
    function Stop-Product {
        & "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile `
            -ExecutionPolicy Bypass -File $upgradeScript -Phase stop
        return $LASTEXITCODE
    }
    function Resume-Product {
        & "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile `
            -ExecutionPolicy Bypass -File $upgradeScript -Phase resume
        return $LASTEXITCODE
    }

    try {
        if (-not (Test-Path -LiteralPath $appExe)) { throw "the app is not installed at $appExe" }
        if (-not (Test-Path -LiteralPath $upgradeScript)) { throw "upgrade-process.ps1 is not installed at $upgradeScript" }

        Write-Host "  launching $appExe the way a pharmacist does"
        $app = Start-Process -FilePath $appExe -PassThru

        $ui = Wait-Ui -Seconds 240
        if (-not $ui) { Show-AppLogs; throw 'the UI did not answer on http://127.0.0.1:3000/ within 240 seconds' }
        $uiText = [string]$ui.Content
        Write-Host "  the UI answered: HTTP $($ui.StatusCode), $($uiText.Length) characters of HTML"
        if ($uiText -notmatch '<html' -and $uiText -notmatch '<!DOCTYPE') { throw 'the UI answered with something that is not HTML' }

        $underRoot = Get-UnderInstallRoot
        $webServer = @($underRoot | Where-Object { $_.Name -eq 'node.exe' })
        Write-Host ("  running out of the install folder: {0}" -f (@($underRoot | ForEach-Object { "$($_.Name) pid $($_.ProcessId)" }) -join ', '))
        if ($webServer.Count -lt 1) { Show-AppLogs; throw 'the web server (resources\web\node.exe) is not running out of the install folder' }
        if (-not (Get-Process -Id $app.Id -ErrorAction SilentlyContinue)) { throw 'the app process exited on its own' }

        $appApi = $null
        try { $appApi = Invoke-WebRequest -Uri 'http://127.0.0.1:8000/api/v1/health' -UseBasicParsing -TimeoutSec 10 } catch { }
        if (-not $appApi -or $appApi.StatusCode -ne 200) { Show-AppLogs; throw 'the app API did not answer on http://127.0.0.1:8000/api/v1/health' }
        Write-Host '  the app API answered on 8000'

        # THE SWEEP, against its real subject: the node.exe child the app spawned.
        $linesBefore = 0
        if (Test-Path -LiteralPath $upgradeStatus) { $linesBefore = @(Get-Content -LiteralPath $upgradeStatus).Count }
        $stopCode = Stop-Product
        if ($stopCode -ne 0) { Show-AppLogs; throw "upgrade-process.ps1 -Phase stop exited $stopCode" }
        Start-Sleep -Seconds 3
        $left = Get-UnderInstallRoot
        if (@($left).Count -gt 0) {
            $names = (@($left | ForEach-Object { "$($_.Name) pid $($_.ProcessId)" }) -join ', ')
            Show-AppLogs
            throw "the stop phase left processes running out of the install folder: $names"
        }
        $newLines = @(Get-Content -LiteralPath $upgradeStatus -ErrorAction SilentlyContinue | Select-Object -Skip $linesBefore)
        $swept = @($newLines | Where-Object { $_ -match 'sweeping .* out of the install folder' })
        foreach ($line in $newLines) { Write-Host "  | $line" }
        if ($swept.Count -gt 0) {
            Write-Host "  the sweep named what it stopped ($($swept.Count) process(es))"
        }
        else {
            # A pass here would be the wrong pass: the tree came down, but not because
            # the sweep did it. The app's own watchdog clears the tree when the app
            # dies, and if that is what happened then this check proves the watchdog
            # works and proves nothing about the sweep. So it fails.
            throw 'nothing was left running, but the sweep did not name a single process it stopped: the app watchdog cleared the tree instead, so this run does not prove the sweep'
        }

        # AND BACK: the resume must bring the app up again, with its web server.
        $resumeCode = Resume-Product
        if ($resumeCode -ne 0) { Show-AppLogs; throw "upgrade-process.ps1 -Phase resume exited $resumeCode" }
        $uiAgain = Wait-Ui -Seconds 240
        if (-not $uiAgain) { Show-AppLogs; throw 'the UI did not answer again after the resume' }
        $back = @(Get-UnderInstallRoot | Where-Object { $_.Name -eq 'node.exe' })
        if ($back.Count -lt 1) { Show-AppLogs; throw 'the web server did not come back with the app' }
        Write-Host '  the app and its web server came back, and the UI answers again'
    }
    catch {
        Write-Host "  FAIL $($_.Exception.Message)" -ForegroundColor Red
        $failed++
    }
    finally {
        # Leave the device as this test found it: nothing running, and no resume file
        # for a watchdog to act on later.
        try { Stop-Product | Out-Null } catch { }
        Start-Sleep -Seconds 2
        foreach ($name in @('upgrade-resume.json', 'upgrade-resume.claimed')) {
            $file = Join-Path $appLogDir $name
            if (Test-Path -LiteralPath $file) { Remove-Item -LiteralPath $file -Force -ErrorAction SilentlyContinue }
        }
    }

    if ($failed -gt 0) { Write-Host "=== app self-test FAILED ($failed)" -ForegroundColor Red; exit 1 }
    Write-Host '=== app self-test passed ===' -ForegroundColor Green
    exit 0
}

try {
    # ------------------------------------------------------------------ the guard
    # A missing variable must fail here, in the first second, naming itself - not at
    # whichever step happens to need it. Run 49165808121 spent 29 minutes in step 3
    # because bootstrap-admin had no password to read and waited on a console that
    # cannot answer; this check would have stopped it before step 0.
    $missingEnv = @()
    foreach ($required in @('PHARMAOS_REHEARSAL_ADMIN_PASSWORD')) {
        if (-not [Environment]::GetEnvironmentVariable($required)) { $missingEnv += $required }
    }
    if ($missingEnv.Count -gt 0) {
        throw "missing required environment variable(s): $($missingEnv -join ', ')"
    }

    # One deadline for the whole rehearsal, checked between steps and used to clamp
    # every long call. The workflow's 30-minute step cap is the backstop, not the
    # design: this budget fails inside the script, naming the step it ran out at.
    $RehearsalBudgetSeconds = 1500
    $script:RehearsalDeadline = (Get-Date).AddSeconds($RehearsalBudgetSeconds)
    Write-Host "  rehearsal budget: $RehearsalBudgetSeconds seconds (the workflow's step cap is 1800)"
    if ($CollectFailures) {
        # Said in the output, not only in a commit message, so a fast run is never
        # read as a full one.
        Write-Host "  DIAGNOSTIC PASS: steps 5-10 collect failures and carry on. This is NOT the gate." -ForegroundColor Yellow
        Write-Host "  A step that needs an earlier step's output is marked NOT RUN, not attempted." -ForegroundColor Yellow
    }

    # ---------------------------------------------------------------- 0. the artifact
    Step 0 "the installed product"
    $Root = if ($InstallRoot) { $InstallRoot } else { Join-Path $env:ProgramFiles "PharmaOS" }
    $ApiExe = Join-Path $Root "resources\api\pharmaos-api.exe"
    $PgBin = Join-Path $Root "resources\pg\bin"
    Assert (Test-Path $ApiExe) "installed API binary exists at $ApiExe"
    Assert (Test-Path (Join-Path $PgBin "initdb.exe")) "bundled PostgreSQL binaries exist"
    if (-not (Test-Path $ApiExe)) { throw "the installer did not lay down $ApiExe" }

    # A clean device: no data root, no keystore, nothing left from an earlier run.
    $DataDir = Join-Path $env:ProgramData "PharmaOS"
    if ($Clean) {
        Get-Process pharmaos-api -ErrorAction SilentlyContinue | Stop-Process -Force
        Invoke-NativeCapped -Executable $ApiExe -Arguments 'device-reset --yes' `
            -Operation 'device-reset' -TimeoutSeconds 120 | Out-Null
        if (Test-Path $DataDir) { Remove-Item -Recurse -Force $DataDir }
    }
    New-Item -ItemType Directory -Force -Path (Join-Path $DataDir "logs") | Out-Null
    $ApiLog = Join-Path $DataDir "logs\api.log"

    # The device runs on a scrubbed PATH: nothing may be needed from the host.
    # Two directories are then put back, and that weakens the claim above, so it is
    # declared rather than hidden: the product is allowed to depend on the OS's own
    # PowerShell, and on nothing else from the host.
    #   WindowsPowerShell\v1.0 - the API's hwid collector launches `powershell` by
    #     name, and every real Windows machine resolves it through this directory.
    #     The scrub removed it, so the collector fell back to the registry
    #     MachineGuid alone and printed a HWID built from one source out of four.
    #     That was the harness, not the product.
    #   the interpreter's Scripts directory - where pip puts the dev-issued licence
    #     CLI. A harness tool; it is not part of what a pharmacy installs.
    $env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"
    # Both states are printed. Two failures were "a command is not resolvable by
    # name" and neither said what PATH held, so the log now carries the scrubbed
    # PATH the failures came from and the PATH the rehearsal actually ran on.
    Write-Host "  rehearsal PATH (scrubbed): $env:PATH"
    $env:PATH = "$env:PATH;$env:SystemRoot\System32\WindowsPowerShell\v1.0"
    if ($env:pythonLocation) { $env:PATH = "$env:PATH;$env:pythonLocation\Scripts" }
    Write-Host "  rehearsal PATH (as run): $env:PATH"
    foreach ($name in @("pharmaos-license", "powershell")) {
        $resolved = Get-Command $name -ErrorAction SilentlyContinue
        if ($resolved) { Write-Host "  ${name}: $($resolved.Source)" }
        else { Write-Host "  ${name}: NOT RESOLVABLE" }
    }
    $env:PHARMAOS_ENV = "production"
    $env:PG_BIN_DIR = $PgBin
    $env:DB_PORT = "$PgPort"
    $env:API_PORT = "$ApiPort"
    $ApiUrl = "http://127.0.0.1:$ApiPort"

    # ---------------------------------------------------------- 1. device provisioning
    Pass-Step

    Step 1 "device provisioning, cluster, schema"
    # The rehearsal drives the device exclusively. A PharmaOS the owner already
    # has open holds the device-wide maintenance lock that migrate takes, and its
    # API child holds the port; stopping it here is what makes a run on a working
    # machine possible at all.
    Get-Process pharmaos-api -ErrorAction SilentlyContinue |
        Stop-Process -Force -ErrorAction SilentlyContinue

    # device-init is idempotent by design (cli.py:_device_init): on a device that
    # already has its keystore and cluster it prints "device already provisioned -
    # nothing to do" and exits 1. That is exactly the case a pharmacy hits when it
    # reinstalls or restores, so the exit code cannot be the assertion: 0 means
    # provisioned now, 1 means already provisioned, 3 means it refused (a cluster
    # without its DB_PASSWORD). This step asserts the END STATE instead - the
    # cluster exists, it runs, the schema is at the version this build ships, and
    # the licence store and keystore are readable - which holds either way.
    $deviceInitRun = Invoke-NativeCapped -Executable $ApiExe -Arguments 'device-init' `
        -Operation 'device-init' -TimeoutSeconds 300
    $deviceInit = $deviceInitRun.ExitCode
    if ($deviceInitRun.Stderr) { Write-Host "  device-init said: $($deviceInitRun.Stderr.Trim())" }
    Assert ($deviceInit -eq 0 -or $deviceInit -eq 1) `
        "device-init ran; exit $deviceInit (0 = provisioned now, 1 = already provisioned)"

    # The cluster this build can open. PG_VERSION carries the major version; the
    # expected one is read from the PostgreSQL binaries the installer laid down,
    # so no number is typed here that could drift from the build.
    $PgData = Join-Path $DataDir "pgdata"
    $PgLog = Join-Path $DataDir "logs\pg.log"
    $pgVersionFile = Join-Path $PgData "PG_VERSION"
    Assert (Test-Path -LiteralPath $pgVersionFile) "the cluster exists ($pgVersionFile)"
    $clusterMajor = (Get-Content -LiteralPath $pgVersionFile -Raw).Trim()
    $pgCtlVersion = (Invoke-NativeCapped -Executable (Join-Path $PgBin 'pg_ctl.exe') `
        -Arguments '--version' -Operation 'pg_ctl-version' -TimeoutSeconds 30).Stdout
    $bundledMajor = [regex]::Match($pgCtlVersion, '(\d+)\.').Groups[1].Value
    Assert ([bool]$bundledMajor -and $clusterMajor -eq $bundledMajor) `
        "the cluster is the version this build ships (PG_VERSION=$clusterMajor, bundled=$bundledMajor)"

    # device-init provisions the cluster; it does not start the server. The
    # runtime starts it before anything connects (orchestrator: pg_ctl start, then
    # pg_isready), so the rehearsal has to do the same or migrate has nothing to
    # talk to - which is how it failed with ConnectionRefused [WinError 1225].
    # pg_ctl status exits 0 when the server is up and 3 when it is not: starting a
    # cluster that is already running is not this step's job, and not an error.
    $pgStatus = Invoke-NativeCapped -Executable (Join-Path $PgBin 'pg_ctl.exe') `
        -Arguments ('-D "{0}" status' -f $PgData) -Operation 'pg_ctl-status' -TimeoutSeconds 30
    if ($pgStatus.ExitCode -ne 0) {
        Invoke-RehearsalProcess -Executable (Join-Path $PgBin 'pg_ctl.exe') `
            -Arguments ('-D "{0}" -w -t 60 start -l "{1}"' -f $PgData, $PgLog) `
            -Operation 'pg_ctl-start' -TimeoutSeconds 90
    }
    Write-Host "  OK   the cluster is running; server log: $PgLog"
    Invoke-RehearsalProcess -Executable (Join-Path $PgBin 'pg_isready.exe') `
        -Arguments "-h 127.0.0.1 -p $PgPort -t 10" -Operation 'pg_isready' -TimeoutSeconds 20
    Write-Host "  OK   the cluster answers pg_isready"
    Invoke-RehearsalProcess -Executable $ApiExe -Arguments 'migrate' `
        -Operation 'migrate' -TimeoutSeconds 180
    Write-Host "  OK   migrate ran (a device already at this schema has nothing to apply)"

    # The schema is at the version THIS build ships: the upgrade preflight compares
    # the installed migration files against the database and lists what is pending.
    # Nothing pending is the end state, whether this run applied them or an earlier
    # one did, and applied_count proves the schema is there at all.
    $preflightRun = Invoke-NativeCapped -Executable $ApiExe -Arguments 'migrate --preflight-only' `
        -Operation 'preflight' -TimeoutSeconds 180
    Assert ($preflightRun.ExitCode -eq 0) "the upgrade preflight answers"
    $preflight = $preflightRun.Stdout | ConvertFrom-Json
    Assert ($preflight.database_reachable) "the database is reachable"
    Assert (@($preflight.pending).Count -eq 0) `
        "no migration is pending (pending=$(@($preflight.pending).Count), applied=$($preflight.applied_count))"
    Assert ($preflight.applied_count -ge 1) "the schema is applied ($($preflight.applied_count) migrations)"

    # The licence store and the device keystore are readable by the account that
    # uses them. device-health reports presence only, never a secret, and a keyring
    # read that fails raises instead of reporting healthy - so exit 0 here is the
    # readable half of the claim and the booleans are the other half.
    $deviceHealthRun = Invoke-NativeCapped -Executable $ApiExe -Arguments 'device-health' `
        -Operation 'device-health' -TimeoutSeconds 60
    Assert ($deviceHealthRun.ExitCode -eq 0) "the keystore answers (device-health)"
    $deviceHealth = $deviceHealthRun.Stdout | ConvertFrom-Json
    Assert ($deviceHealth.cluster_present) "device-health sees the cluster"
    # AN UNACTIVATED DEVICE HAS NO STORE FILE, AND THAT IS THE STATE TO ASSERT.
    # The installer creates the DIRECTORY and not the file (f90207bc), and the product writes the
    # file on its first licensing write, so `license_store_present` is false here BY DESIGN - this
    # line used to assert it true and failed on the exact state the product now intends.
    #
    # THE PATTERN, because this is the third assertion in this chain written against a later state
    # and run on a fresh device (the keystore entry at 2a6cd9b3, then this): a rehearsal asserts
    # what must be true AT THIS POINT IN THE SEQUENCE, not what will be true at the end of it. Ask
    # of every Assert here: has the thing that creates this already run?
    #
    # So this asserts three things that are true now - the directory the API reads exists, it is
    # writable by this account, and the store file is either absent or non-empty - and a ZERO-BYTE
    # file is still the defect it was when f90207bc named it.
    $dataDir = [string]$deviceHealth.data_dir
    # A NON-EMPTY CHECK, NOT A TRUTHINESS CHECK. `Assert ($dataDir)` handed Assert a string, and the
    # parameter binder rejected it before the check could run - see the comment on Assert.
    Assert (-not [string]::IsNullOrWhiteSpace($dataDir)) "device-health reports the data directory it reads"
    Assert (Test-Path -LiteralPath $dataDir -PathType Container) `
        "the data directory exists: $dataDir"
    $writeProbe = Join-Path $dataDir '.rehearsal-write-probe'
    $dataDirWritable = $true
    try {
        Set-Content -LiteralPath $writeProbe -Value 'probe' -ErrorAction Stop
    } catch {
        $dataDirWritable = $false
    }
    if (Test-Path -LiteralPath $writeProbe) {
        Remove-Item -LiteralPath $writeProbe -Force -ErrorAction SilentlyContinue
    }
    Assert $dataDirWritable "the data directory is writable by this account: $dataDir"
    $storeFile = Join-Path $dataDir 'license-store.json'
    switch ($deviceHealth.license_store_present) {
        $true {
            $storeLength = (Get-Item -LiteralPath $storeFile -ErrorAction SilentlyContinue).Length
            Assert ($storeLength -gt 0) `
                "the licence store is present and not zero bytes: $storeFile ($storeLength bytes)"
        }
        $false {
            Assert (-not (Test-Path -LiteralPath $storeFile)) `
                "device-health reports the licence store absent, and no file is there: $storeFile"
            Write-Host "  OK   no licence store yet, which is the unactivated state: the installer creates the directory, not the file"
        }
        default {
            # An instrument that cannot say "not measured" says something false instead.
            Write-Host "  --   the licence store could not be inspected under this account (unmeasured, not passed)"
        }
    }
    # TWO CATEGORIES, EACH ASSERTED WHERE IT BECOMES TRUE.
    # This used to demand every secret here, at provisioning time, and on a fresh device it failed
    # on LICENSE_CLOCK_HMAC_KEY - the first defect this rehearsal has caught that no unit test could,
    # because the suite runs against a dev store that already holds that key. The clock key is not a
    # provisioning secret: keystore.get_or_create_clock_hmac_key() mints it inside the licence boot's
    # virgin branch (licensing/state.py), so it exists only after the first licensing read. Asserting
    # it here would demand a key the product deliberately creates later; asserting it nowhere would
    # leave that minting unmeasured on a real device. So: device-init's secrets here, the clock key
    # after the API's first boot - and each message says which category failed, because the next
    # person to see this red needs to know instantly whether device-init broke or the licensing path.
    $provisionedSecrets = @($deviceHealth.keystore.PSObject.Properties |
        Where-Object { $_.Name -ne 'LICENSE_CLOCK_HMAC_KEY' })
    $missingProvisioned = @($provisionedSecrets |
        Where-Object { -not $_.Value } | ForEach-Object { $_.Name })
    # A PASSING LINE MUST NOT READ LIKE A FAILURE. Assert prints "OK   <message>" when the condition
    # holds, so the message has to be a statement of what passed; the run on 51058650293 printed
    # "OK   PROVISIONING secret missing from the keystore...", which is a true verdict in words that
    # say the opposite. The category is named either way, because that is what tells the next reader
    # whether device-init or the licensing path is at fault.
    if ($missingProvisioned.Count -eq 0) {
        Write-Host "  OK   every PROVISIONING secret is present in the keystore (device-init's job, not the licensing path)"
    } else {
        Assert $false "PROVISIONING secret missing from the keystore (device-init's job, not the licensing path): $($missingProvisioned -join ', ')"
    }
    # The schema exists, so the server can start. The orchestrator does this for
    # a pharmacy (pg_ctl start, API child, health wait); here the rehearsal does
    # it, and the wait is part of it: step 2 is the first call that needs the
    # server, and it must fail on the product, not on a race with startup.
    Start-DeviceApi
    Wait-ForApi -Path "/api/v1/health" -TimeoutSeconds 90
    Write-Host "  OK   the API answers $ApiUrl"

    # The API's first boot is the first licensing read, so the licence-clock key must exist now.
    # If this fails it is the licensing path, not device-init - which is exactly the distinction the
    # assertion above could not make.
    $afterBootRun = Invoke-NativeCapped -Executable $ApiExe -Arguments 'device-health' `
        -Operation 'device-health' -TimeoutSeconds 60
    Assert ($afterBootRun.ExitCode -eq 0) "the keystore still answers after the first boot"
    $afterBoot = $afterBootRun.Stdout | ConvertFrom-Json
    # THE FILE IS WHAT THE BOOT PATH WRITES; THE KEYSTORE ENTRY IS POST-ACTIVATION.
    #
    # This asserted $afterBoot.keystore.LICENSE_CLOCK_HMAC_KEY, which is the KEYRING entry, on a
    # device that has never been activated - and nothing on the boot path puts a key there.
    # get_or_create_clock_hmac_key() (security/keystore.py:454-494) resolves keyring ->
    # <data_dir>/licence-clock.key and, on the create branch, writes ONLY the file (O_EXCL, 0600,
    # fsync'd) and returns "file-created". set_clock_hmac_key() is the function that writes the
    # keystore, and it is called from exactly three places: activation.py:181 when a licence is
    # activated, and backup_service.py:1498 and :1520 on a restore. So the keystore entry is a
    # POST-ACTIVATION state and this assertion could only ever pass after step 2 had run.
    #
    # A rehearsal that asserts a post-activation state before the activation is measuring the wrong
    # store, and it hid a real finding behind its own red: the api.log of run 51381591730 carries
    # "licensing boot: programdata store does not authenticate under this data dir's key
    # (programdata:corrupt) - treated as absent here, not as a rollback", because
    # install-steps.ps1:123-129 creates an EMPTY %ProgramData%\PharmaOS\license-store.json before
    # the API ever runs and licensing/external_stores.py:66-86 reads a present-but-unparseable store
    # as corrupt. Both are named in the report that accompanies this change; neither is fixed here.
    # WHAT IS ASSERTED IS THAT THE KEY EXISTS SOMEWHERE DURABLE, and each side is named for what it
    # means: the file is what a virgin boot writes, the keystore entry is what an activation writes.
    # A disjunction, not a weakened assertion - "neither" is the only failing state, and it is
    # exactly the one that matters (a device with no clock key cannot verify its own chain).
    $clockKeyFile = Join-Path $env:ProgramData 'PharmaOS\licence-clock.key'
    $clockKeyFileExists = Test-Path $clockKeyFile
    $clockKeyInKeystore = [bool]$afterBoot.keystore.LICENSE_CLOCK_HMAC_KEY
    Assert ($clockKeyFileExists -or $clockKeyInKeystore) "no licence-clock key after the first boot: $clockKeyFile is absent AND the keystore has no LICENSE_CLOCK_HMAC_KEY. get_or_create_clock_hmac_key() creates the file in the virgin branch and set_clock_hmac_key() writes the keystore on activation, so a red here means the licensing path did not run or refused - read api.log, not this message"
    if ($clockKeyFileExists) {
        $acl = Get-Acl $clockKeyFile
        Write-Host "  OK   the first boot minted the durable licence-clock key: $clockKeyFile (owner $($acl.Owner))"
    } else {
        Write-Host "  OK   the licence-clock key is in the keystore (post-activation state); the durable file is not on this device"
    }
    if ($clockKeyInKeystore -and -not $clockKeyFileExists) {
        Write-Host "  NOTE keystore only - a keyring-less boot on this device would have no fallback to read"
    }

    # --------------------------------------------------------------- 2. the licence
    Pass-Step

    Step 2 "licence activation (PRE-ISSUED DEV LICENCE - see the gap below)"
    # GAP, stated on this line as required: no real customer licence exists yet.
    # This run ACTIVATES a licence that was issued ahead of time with
    # tools/license-cli - signed by the keypair whose public half is baked into the
    # build (vendor_key.py), bound to this device's HWID, and marked DEV-ISSUED in
    # its own customer field. Nothing is issued here, and the transcript says so.
    #
    # The issuer key deliberately does not exist in CI. A repository secret is
    # readable by any workflow in the repository, and that key signs every licence
    # the product will ever issue: a permanent exposure for a temporary test.
    $LicenseFile = Join-Path $env:TEMP "rehearsal.license"
    # `health` reports the database and takes no arguments, so `health --json`
    # failed and the licence step was never exercised. The HWID comes from its own
    # subcommand, which needs no server and no licence.
    Invoke-RehearsalProcess -Executable $ApiExe -Arguments 'hwid' `
        -Operation 'hwid' -TimeoutSeconds 60
    $hwidResult = Get-Content -LiteralPath (Join-Path $DataDir 'logs\rehearsal-hwid.stdout.log') -Raw |
        ConvertFrom-Json
    # WHAT THE PRODUCT REQUIRES, AND WHAT IT ONLY REPORTS. This assertion used to demand all four
    # sources, and on 31 Dec 2026 that stopped the rehearsal at its second step on a hosted runner
    # whose disk serial is not readable: 'Assertion failed: HWID sources complete; missing or
    # unverified: disk'. The product's rule is narrower and says so in its own docstring
    # (apps/api/src/pharmaos_api/licensing/hwid.py, hwid_from_sources): baseboard and processor are
    # required, and disk and machine_guid are accepted, logged and NOT hashed - "a disk swap and a
    # Windows reinstall do not make it a different pharmacy". A rehearsal stricter than the thing it
    # rehearses refuses a device the product accepts, which is a red about the harness.
    #
    # The two lists are declared here, in one place, so a test can parse them:
    # apps/api/tests/test_rehearsal_hwid_rule_matches_the_product.py derives the product's required
    # set by calling hwid_from_sources with each source removed, and refuses if these drift apart.
    $RequiredHwidSources = @('baseboard', 'processor')
    $ReportedHwidSources = @('baseboard', 'processor', 'disk', 'machine_guid')
    $missingSources = @()
    foreach ($source in $ReportedHwidSources) {
        $present = $hwidResult.sources_present.$source
        if ($present -is [bool] -and $present) {
            Write-Host "  HWID source ${source}: present"
        }
        else {
            Write-Host "  HWID source ${source}: missing"
            $missingSources += $source
        }
    }
    $missingRequired = @($missingSources | Where-Object { $RequiredHwidSources -contains $_ })
    Assert ($missingRequired.Count -eq 0) "HWID sources the product requires are missing: $($missingRequired -join ', ') (the product requires $($RequiredHwidSources -join ' + ') and does not hash disk or machine_guid)"
    # THE LINE THAT SAYS WHAT WAS NOT REQUIRED. A transcript that prints four present sources reads as
    # four required sources to anyone who was not there, and that indistinction is exactly what made
    # the 31 Dec red look like a product rule. This line names the sources the product did not need on
    # this machine, so a PASS here can never be read as a full four-source fingerprint on a real device.
    $notRequired = @($ReportedHwidSources | Where-Object { $RequiredHwidSources -notcontains $_ })
    $notRequiredState = ($notRequired | ForEach-Object {
            $present = $hwidResult.sources_present.$_
            if ($present -is [bool] -and $present) { "${_}: present, not hashed" } else { "${_}: missing, not hashed" }
        }) -join '; '
    Write-Host "  HWID required by the product: $($RequiredHwidSources -join ' + ') - all present"
    Write-Host "  HWID reported and NOT required: $notRequiredState"
    $hwid = $hwidResult.hwid
    Assert ($hwid -cmatch '^PHAR-[A-Z0-9]{4}(-[A-Z0-9]{4}){3}$') 'device HWID has the expected format'
    # Printed so the licence can be issued against the value the fixed build
    # actually reports. It is not a secret: the activation screen shows it.
    Write-Host "  device HWID: $hwid"
    if (-not $env:PHARMAOS_REHEARSAL_LICENSE) {
        # No licence was handed in. The honest answer is that activation is
        # UNPROVEN - not passed, and not a reason to abandon the checks that do not
        # depend on it. The run continues and the summary says so.
        Write-Host "  UNPROVEN licence activation: PHARMAOS_REHEARSAL_LICENSE is not set." -ForegroundColor Yellow
        Mark-Unproven
        # AND THE STEPS BEHIND THIS ONE ARE NOT MEASURED. Every one of them signs in first, and an
        # unactivated device refuses a login BY DESIGN - run 51405977626 died here with
        # "HTTP 403 ... E-LIC-001 License activation required", which is the product behaving correctly
        # and the rehearsal scoring a step it could not test as a failure. "2/11 passed" reads as nine
        # failures; the truth is two steps measured and passed and nine not measured for a stated
        # reason, and those are different facts about the product.
        $StoppedFor = 'no licence in this run: activation was not tested, and every step behind it needs an activated device (the API answers a login with E-LIC-001)'
        Write-Host "  NOT RUN: every step behind this one needs an activated device, so this run measures nothing further." -ForegroundColor Yellow
        throw 'REHEARSAL_STOPPED_FOR_UNPROVEN_ACTIVATION'
    }
    else {
        [System.IO.File]::WriteAllText(
            $LicenseFile, $env:PHARMAOS_REHEARSAL_LICENSE, (New-Object System.Text.UTF8Encoding($false)))
        $licence = Get-Content -LiteralPath $LicenseFile -Raw | ConvertFrom-Json
        Assert ($licence.format -eq 'pharmaos-license-v1') `
            "the pre-issued licence is a pharmaos-license-v1 container (kid=$($licence.kid))"
        Assert ($licence.payload.customer -match 'DEV-ISSUED') `
            "the licence says DEV-ISSUED in its own customer field ($($licence.payload.customer))"
        Assert ([datetime]$licence.payload.valid_until -gt (Get-Date).ToUniversalTime()) `
            "the licence is still valid (valid_until=$($licence.payload.valid_until))"
        # Bound to THIS device: a licence that leaked would open exactly one machine.
        Assert ($licence.payload.hwid -eq $hwid) `
            "the licence is bound to this device's HWID ($($licence.payload.hwid))"
        Write-Host "  NOTE this run activated a PRE-ISSUED DEV licence ($($licence.payload.license_id), $($licence.payload.kind)); it issued nothing."
        $lic = Invoke-Api -Uri "$ApiUrl/api/v1/license/activate" -Method Post -InFile $LicenseFile -ContentType 'application/octet-stream' -TimeoutSec 60
        Assert ($lic.data.status -eq 'active') "the device reports the pre-issued licence active"

        # The property a customer depends on, and nobody had ever checked it:
        # installing over a device that already has a licence must leave that
        # licence active and unchanged - with the product RUNNING, which is the
        # normal case, because the product registers scheduled tasks. The installer
        # stops it before it writes a single file (customInit ->
        # installer/upgrade-process.ps1 -Phase stop) and starts it again afterwards
        # (-Phase resume). Nothing here stops or starts the product: if the
        # installer does not do it, this step fails.
        if ($InstallerSetup -and (Test-Path -LiteralPath $InstallerSetup)) {
            # GET /license/status never returns a license_id: public_view in
            # licensing/runtime.py keeps the signature, the customer and the licence
            # id off the authenticated surface by design. The first version of this
            # check compared data.license_id on both sides, which is always null -
            # null -eq null, a pass that proved nothing. Assert-SameLicence asserts
            # the fields the device does report.
            $licBefore = Invoke-Api -Uri "$ApiUrl/api/v1/license/status" -TimeoutSec 60
            Write-Host "  reinstall: licence before is $($licBefore.data.status), valid_until $($licBefore.data.valid_until), hwid $($licBefore.data.hwid)"
            Assert (($licBefore.data.status -eq 'active') -and [bool]$licBefore.data.valid_until) `
                'the licence is active and carries a valid_until before the reinstall'
            Assert ((Get-Process pharmaos-api -ErrorAction SilentlyContinue) -ne $null) `
                'the API is running before the reinstall (the installer has to stop it itself)'

            # install-status.txt is the only record of which step the install
            # reached, and a file with no new line in it looked exactly like a step
            # that ran. Run 49227630387 took a reading of that file to notice the
            # install never started. The absence of a new step=start line is now a
            # failure in its own right.
            $statusFile = Join-Path $env:ProgramData 'PharmaOS\logs\install-status.txt'
            $statusLinesBefore = 0
            if (Test-Path -LiteralPath $statusFile) {
                $statusLinesBefore = @(Get-Content -LiteralPath $statusFile).Count
            }
            $upgradeStatusFile = Join-Path $env:ProgramData 'PharmaOS\logs\upgrade-status.txt'
            $upgradeLinesBefore = 0
            if (Test-Path -LiteralPath $upgradeStatusFile) {
                $upgradeLinesBefore = @(Get-Content -LiteralPath $upgradeStatusFile).Count
            }

            $setupRun = Start-Process -FilePath $InstallerSetup -PassThru -ArgumentList '/S'
            if (-not $setupRun.WaitForExit(900000)) {
                # Evidence before the throw, so the next failure names its cause
                # instead of costing another run to find out what the installer was
                # doing and whether it ever reached install-steps.ps1.
                Write-Host '  the installer did not finish in 15 minutes; collecting evidence'
                Get-CimInstance Win32_Process |
                    Select-Object ProcessId, ParentProcessId, Name, CommandLine |
                    Format-Table -AutoSize | Out-String -Width 400 | Write-Host
                foreach ($file in @($statusFile, $upgradeStatusFile)) {
                    if (Test-Path -LiteralPath $file) {
                        Write-Host "  === $file"
                        Get-Content -LiteralPath $file | Select-Object -Last 8 |
                            ForEach-Object { Write-Host "  | $_" }
                    }
                    else { Write-Host "  $file does not exist" }
                }
                Stop-Process -Id $setupRun.Id -Force -ErrorAction SilentlyContinue
                throw 'the installer did not finish within 15 minutes when run over a running product'
            }
            # The installer's contract, from installer.nsh: 0 = installed and
            # everything that was running is running again; 3 = aborted before a
            # file was written, product put back; 4 = files written but the install
            # steps failed, product put back; 5 = installed but the product could
            # not be restarted. Anything else is NSIS's own abort (2) and says
            # nothing. The reason is in upgrade-status.txt, so it is printed here
            # before the code is judged.
            $upgradeAfter = @(Get-Content -LiteralPath $upgradeStatusFile -ErrorAction SilentlyContinue)
            $newUpgrade = @($upgradeAfter | Select-Object -Skip $upgradeLinesBefore)
            Write-Host "  upgrade-status.txt: $($newUpgrade.Count) new lines"
            foreach ($line in $newUpgrade) { Write-Host "  | $line" }
            if ($setupRun.ExitCode -ne 0) {
                # A non-zero exit has to name its own cause, or the next run costs
                # another hour of inference. Exit 2 is NOT one of this installer's
                # codes (0/3/4/5, installer.nsh): it is NSIS's own Abort, most often
                # electron-builder's handleUninstallResult when the OLD uninstaller
                # could not replace a file something still had open. So print what the
                # uninstaller said, and everything still running out of the install
                # folder - a child process the stop phase did not know about is the
                # usual answer.
                $uninstallStatus = Join-Path $env:ProgramData 'PharmaOS\logs\uninstall-status.txt'
                if (Test-Path -LiteralPath $uninstallStatus) {
                    Write-Host '  === uninstall-status.txt, last 12 lines'
                    Get-Content -LiteralPath $uninstallStatus | Select-Object -Last 12 |
                        ForEach-Object { Write-Host "  | $_" }
                }
                else { Write-Host '  uninstall-status.txt does not exist (the old uninstaller did not run)' }
                $productRoot = $env:ProgramW6432
                if (-not $productRoot) { $productRoot = $env:PROGRAMFILES }
                $installRoot = (Join-Path $productRoot 'PharmaOS').TrimEnd('\') + '\'
                $alive = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
                        $_.ExecutablePath -and $_.ExecutablePath.StartsWith(
                            $installRoot, [System.StringComparison]::OrdinalIgnoreCase)
                    })
                if (@($alive).Count -eq 0) {
                    Write-Host "  nothing is running out of $installRoot"
                }
                else {
                    Write-Host "  still running out of ${installRoot}:"
                    foreach ($process in $alive) {
                        Write-Host "  | $($process.Name) pid $($process.ProcessId) $($process.ExecutablePath)"
                    }
                }
            }
            $installerCodes = @{
                0 = 'installed, and everything that was running is running again'
                3 = 'aborted before a file was written; the running product was put back'
                4 = 'files written but the install steps failed; the product was put back'
                5 = 'installed, but the product could not be restarted'
            }
            $codeMeaning = $installerCodes[[int]$setupRun.ExitCode]
            if (-not $codeMeaning) { $codeMeaning = 'an exit code the installer does not define' }
            Assert ($setupRun.ExitCode -eq 0) `
                "the installer ran over a running product and exited 0 (exit $($setupRun.ExitCode): $codeMeaning)"

            # The install must have got as far as running its own steps. Before this
            # assertion, "no step=start line" was the evidence that the install had
            # hung before install-steps.ps1, and it took reading the file to see it.
            $statusAfter = @(Get-Content -LiteralPath $statusFile -ErrorAction SilentlyContinue)
            $newStatus = @($statusAfter | Select-Object -Skip $statusLinesBefore)
            Assert ($newStatus.Count -gt 0) `
                "the install wrote to install-status.txt ($($newStatus.Count) new lines)"
            Assert (@($newStatus | Where-Object { $_ -match 'step=start' }).Count -ge 1) `
                'the install reached install-steps.ps1 (a new step=start line)'
            Assert ("$($newStatus[-1])" -match 'step=done') `
                "the install steps finished (last line: $($newStatus[-1]))"
            Assert (@($newUpgrade | Where-Object { $_ -match 'resumed' }).Count -ge 1) `
                'the installer put the product back itself (upgrade-process.ps1 -Phase resume)'

            # Nothing below starts the cluster or the API: the installer did, and a
            # rehearsal that restarts them itself would hide the case this step
            # exists to prove.
            Wait-ForApi -Path "/api/v1/health" -TimeoutSeconds 180
            Write-Host '  the API answered without the rehearsal starting it'
            $licAfter = Invoke-Api -Uri "$ApiUrl/api/v1/license/status" -TimeoutSec 60
            Write-Host "  reinstall: licence after is $($licAfter.data.status), valid_until $($licAfter.data.valid_until), hwid $($licAfter.data.hwid)"
            Assert-SameLicence -Before $licBefore.data -After $licAfter.data

            # A comparison that cannot fail proves nothing. The licence survived, so
            # this asserts the check itself bites: the same comparison, run against a
            # wiped licence (unlicensed, no valid_until), must throw. This is the
            # defect the first version of this check had - null -eq null - and the
            # only thing that makes the line above trustworthy is seeing this one fail.
            $wiped = [pscustomobject]@{
                status = 'unlicensed'; valid_until = $null; hwid = $licAfter.data.hwid
            }
            $bit = $false
            try { Assert-SameLicence -Before $licAfter.data -After $wiped }
            catch { $bit = $true; Write-Host "  mutation control threw as it must: $($_.Exception.Message)" }
            Assert $bit 'the licence check fails on a wiped licence (mutation control)'
        }
        else {
            Write-Host "  reinstall check skipped: no -InstallerSetup path was given"
        }
        Pass-Step
    }

    # ---------------------------------------------------------------- 3. branch, users

    Step 3 "branch, users and roles"
    # Same defect class as step 1. bootstrap-admin exits 1 when a user already
    # exists ("the first-run step is already done"), and bootstrap-branch exits 1
    # when a branch already exists. Both are the correct answer on a device that
    # was set up before, so what is asserted below is the end state - the owner can
    # sign in, and exactly one branch exists - not which run created it.
    # bootstrap-admin takes its password from PHARMAOS_ADMIN_PASSWORD and falls
    # back to an interactive getpass prompt when that is unset (cli.py:1496).
    # Nothing here can answer a prompt, so an unset variable is a silent hang:
    # run 49165808121 sat in this step for 29 minutes and ended at the step
    # timeout with no failure line, which is the same defect class as the rest of
    # this file - a step that had never executed anywhere. The workflow supplies
    # the rehearsal secret; this hands it to the one command that reads it, the
    # way installer/smoke-test.ps1 already does.
    if (-not $env:PHARMAOS_ADMIN_PASSWORD) {
        $env:PHARMAOS_ADMIN_PASSWORD = $env:PHARMAOS_REHEARSAL_ADMIN_PASSWORD
    }
    Assert ([bool]$env:PHARMAOS_ADMIN_PASSWORD) `
        "the admin password is available to bootstrap-admin (PHARMAOS_ADMIN_PASSWORD or the rehearsal secret)"
    $adminRun = Invoke-NativeCapped -Executable $ApiExe `
        -Arguments 'bootstrap-admin --username admin --full-name "Launch Rehearsal Owner"' `
        -Operation 'bootstrap-admin' -TimeoutSeconds 120
    $bootstrapAdmin = $adminRun.ExitCode
    if ($adminRun.Stderr) { Write-Host "  bootstrap-admin said: $($adminRun.Stderr.Trim())" }
    Assert ($bootstrapAdmin -eq 0 -or $bootstrapAdmin -eq 1) `
        "bootstrap-admin ran; exit $bootstrapAdmin (0 = created, 1 = a user already exists)"
    $branchRun = Invoke-NativeCapped -Executable $ApiExe `
        -Arguments 'bootstrap-branch --name "Launch Rehearsal Pharmacy"' `
        -Operation 'bootstrap-branch' -TimeoutSeconds 60
    $branchOut = "$($branchRun.Stdout)`n$($branchRun.Stderr)"
    # Both answers carry the branch id: "branch created: <id>" and
    # "branch already exists: <name> (<id>)".
    $branchId = [regex]::Match(
        $branchOut,
        '[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}').Value
    Assert ([bool]$branchId) "exactly one branch exists ($branchId)"

    # Login issues the httpOnly session cookie plus a readable CSRF cookie, and
    # every mutating endpoint checks that the CSRF cookie matches the
    # X-CSRF-Token header. Without the session and the header each POST comes back
    # 403 CSRF_FAILED, which is why the calls below carry -WebSession $web.
    $login = Invoke-Api -Uri "$ApiUrl/api/v1/auth/login" -Method Post -ContentType 'application/json' `
        -Body (@{ username = "admin"; password = $env:PHARMAOS_REHEARSAL_ADMIN_PASSWORD } | ConvertTo-Json) `
        -SessionVariable web -TimeoutSec 60
    $csrfCookie = $web.Cookies.GetCookies($ApiUrl) | Where-Object { $_.Name -eq 'pharmaos_csrf' } | Select-Object -First 1
    Assert ([bool]$csrfCookie) "login issued the CSRF cookie the mutating endpoints require"
    $Headers = @{ Authorization = "Bearer $($login.data.access_token)"; 'X-CSRF-Token' = $csrfCookie.Value }
    Assert ([bool]$login.data.access_token) "the owner can sign in"

    # GENERATED PER RUN. This rehearsal creates a real cashier account on the device; a
    # password written into the repository is a credential, not a fixture.
    $cashierBytes = New-Object byte[] 18
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($cashierBytes)
    $cashierPassword = ([Convert]::ToBase64String($cashierBytes) -replace '[^A-Za-z0-9]', '') + '!Aa1'
    $cashier = @{ username = "cashier1"; full_name = "Launch Cashier"; password = $cashierPassword; role_code = "cashier" }
    # The request takes role_code; the response serialises the same value as
    # "role" (routers/users.py _serialize). Run 49204938854 asserted the request's
    # field name against the response and failed on a user that had been created
    # correctly. And on a device that has been set up before the user already
    # exists, which comes back 409 - the end state is what is asserted, the same
    # way bootstrap-admin's "already exists" is accepted one assertion above.
    $cashierRole = $null
    try {
        $created = Invoke-Api -Uri "$ApiUrl/api/v1/users" -Method Post -Headers $Headers -WebSession $web -ContentType 'application/json' -Body ($cashier | ConvertTo-Json) -TimeoutSec 60
        $cashierRole = $created.data.role
    }
    catch {
        # 409 is the end state this step asserts (a user that already exists), not a
        # failure. Invoke-Api reports the status on its own exception type.
        $failure = $_.Exception
        if (-not ($failure -is [ApiCallException]) -or $failure.StatusCode -ne 409) { throw }
        $existing = Invoke-Api -Uri "$ApiUrl/api/v1/users?limit=50" -Headers $Headers -WebSession $web -TimeoutSec 60
        $found = @($existing.data) | Where-Object { $_.username -eq 'cashier1' } | Select-Object -First 1
        if (-not $found) { throw "the cashier could not be created (409) and is not in the user list" }
        $cashierRole = $found.role
        Write-Host "  the cashier already exists on this device (409); checking its role instead"
    }
    Assert ($cashierRole -eq 'cashier') "the cashier exists with the cashier role (role=$cashierRole)"
    $roles = Invoke-Api -Uri "$ApiUrl/api/v1/roles" -Headers $Headers -WebSession $web -TimeoutSec 60
    Assert ($roles.data.Count -ge 1) "the roles list is readable and non-empty"

    # ------------------------------------------------------------ 4. catalogue import
    Pass-Step

    Step 4 "catalogue import"
    # The fixture lives in its own UTF-8 file, not in this script. A PowerShell
    # 5.1 host reads a BOM-less .ps1 as ANSI, which turned the Arabic trade names
    # below into quote bytes and stopped the rehearsal with a parser error before
    # it could execute a single step. Copy the file byte for byte so the server
    # receives exactly the committed UTF-8 bytes.
    $csvSource = Join-Path $PSScriptRoot 'rehearsal\catalog-import.csv'
    Assert (Test-Path $csvSource) "the catalogue fixture is present ($csvSource)"
    $csv = Join-Path $env:TEMP "rehearsal-catalog.csv"
    Copy-Item -Path $csvSource -Destination $csv -Force
    # NOTE: the import endpoint is multipart; the exact field names are read from the
    # server's own template so the rehearsal cannot drift from it.
    $template = Invoke-Api -Raw -Uri "$ApiUrl/api/v1/catalog/import-template" -Headers $Headers -WebSession $web -TimeoutSec 120
    Assert ($template.StatusCode -eq 200) "the import template is downloadable"
    # branch_id is a required form field of the endpoint (routers/catalog.py), so
    # without it the import answers 422 and this step never ran on any device.
    $import = Invoke-Api -Uri "$ApiUrl/api/v1/catalog/import" -Method Post -Headers $Headers -WebSession $web -TimeoutSec 120 -Form @{
        file = Get-Item $csv; kind = 'catalog'; dry_run = 'false'; branch_id = $branchId
    }
    # The response carries no "imported" field: an execute returns total/created/
    # updated/batches/quantity_total/rejected, or aborted=true when any row failed
    # (the import is all-or-nothing). The end state is the same whether this run
    # created the rows or an earlier one did.
    Assert ($import.data.total -ge 2) "the fixture carried at least two rows (total=$($import.data.total))"
    if ($import.data.aborted) {
        foreach ($rejected in @($import.data.rejected)) {
            Write-Host "  REJECTED row $($rejected.row) $($rejected.trade_name): $(@($rejected.reasons) -join ', ')" -ForegroundColor Red
        }
    }
    Assert (-not $import.data.aborted) `
        "the fixture imported cleanly (created=$($import.data.created), updated=$($import.data.updated), rejected=$(@($import.data.rejected).Count))"

    # Re-running the same file must not double the catalogue.
    $again = Invoke-Api -Uri "$ApiUrl/api/v1/catalog/import" -Method Post -Headers $Headers -WebSession $web -TimeoutSec 120 -Form @{
        file = Get-Item $csv; kind = 'catalog'; dry_run = 'false'; branch_id = $branchId
    }
    Assert ($again.data.created -eq 0) "a second import of the same file creates nothing (created=$($again.data.created))"

    # ------------------------------------------------------- the real shape, at size
    # Two rows prove the endpoint works; they do not prove a pharmacy can be set up.
    # The real workbook is 33,374 rows with duplicate prices and placeholder
    # barcodes. PHARMAOS_REHEARSAL_SCALE_ROWS turns this on (0 = off, so the eleven
    # steps stay inside their budget until they are green).
    $scaleRows = 0
    if ($env:PHARMAOS_REHEARSAL_SCALE_ROWS) { $scaleRows = [int]$env:PHARMAOS_REHEARSAL_SCALE_ROWS }
    if ($scaleRows -gt 0) {
        $scaleCsv = Join-Path $env:TEMP 'rehearsal-scale.csv'
        $columns = @(
            'trade_name_en', 'trade_name_ar', 'scientific_name', 'manufacturer', 'drug_class',
            'route', 'requires_prescription', 'controlled_substance', 'gtin', 'price_egp',
            'branch', 'batch_number', 'expiry_date', 'quantity', 'purchase_price',
            'reorder_point', 'min_stock_level', 'max_stock_level', 'shelf_location'
        )
        # A few repeated prices and a placeholder barcode family, which is what the
        # real workbook has: prices that repeat, and barcodes that are not barcodes.
        $prices = @('10.00', '12.50', '25.00', '42.50', '7.75')
        $expiry = (Get-Date).AddYears(3).ToString('yyyy-MM-dd')
        $builder = New-Object System.Text.StringBuilder
        [void]$builder.AppendLine(($columns -join ','))
        for ($i = 1; $i -le $scaleRows; $i++) {
            $gtin = '6224{0:D9}' -f $i
            if ($i % 10 -eq 0) { $gtin = '0000000000000' }
            $row = @(
                "Rehearsal Scale $('{0:D6}' -f $i)", "مقياس تجريبي $i", "Substance $i",
                'Rehearsal Pharma', 'Analgesic', 'oral', '0', '0', $gtin,
                $prices[$i % $prices.Count], '', "SCALE-$('{0:D6}' -f $i)", $expiry,
                '10', '5.0000', '', '', '', ''
            )
            [void]$builder.AppendLine(($row -join ','))
        }
        [System.IO.File]::WriteAllText($scaleCsv, $builder.ToString(), (New-Object System.Text.UTF8Encoding($false)))
        $scaleSizeMb = [math]::Round((Get-Item $scaleCsv).Length / 1MB, 2)
        Write-Host "  scale fixture: $scaleRows rows, $scaleSizeMb MB at $scaleCsv"
        $started = Get-Date
        $scaleImport = Invoke-Api -Uri "$ApiUrl/api/v1/catalog/import" -Method Post `
            -Headers $Headers -WebSession $web -TimeoutSec 1800 -Form @{
            file = Get-Item $scaleCsv; kind = 'catalog'; dry_run = 'false'; branch_id = $branchId
        }
        $elapsed = [math]::Round(((Get-Date) - $started).TotalSeconds, 1)
        $perThousand = [math]::Round(($elapsed / $scaleRows) * 1000, 1)
        Write-Host ("  scale import: total={0} created={1} updated={2} batches={3} quantity_total={4} in {5}s ({6}s per 1000 rows)" -f `
                $scaleImport.data.total, $scaleImport.data.created, $scaleImport.data.updated,
                $scaleImport.data.batches, $scaleImport.data.quantity_total, $elapsed, $perThousand)
        if ($scaleImport.data.aborted) {
            foreach ($rejected in @($scaleImport.data.rejected)) {
                Write-Host "  REJECTED row $($rejected.row) $($rejected.trade_name): $(@($rejected.reasons) -join ', ')" -ForegroundColor Red
            }
        }
        Assert (-not $scaleImport.data.aborted) "the $scaleRows-row import completed"
        Assert ([int]$scaleImport.data.total -eq $scaleRows) `
            "the import counted every row (total=$($scaleImport.data.total), expected $scaleRows)"
        Assert (([int]$scaleImport.data.created + [int]$scaleImport.data.updated) -eq $scaleRows) `
            "every row is accounted for (created=$($scaleImport.data.created), updated=$($scaleImport.data.updated))"
        Assert-ImportElapsed -Seconds $elapsed -Rows $scaleRows -BudgetSeconds 600

        # And it must say WHY it rejects a row, not just that it did. Three rows, three
        # different defects, all-or-nothing: the response names each row and reason.
        $badCsv = Join-Path $env:TEMP 'rehearsal-bad.csv'
        $bad = @(
            ($columns -join ','),
            'Rehearsal Bad Zero Price,,S,,,,,0,6224000099901,,BAD-1,2029-01-31,10,5.0000,,,,',
            'Rehearsal Bad No Batch,,S,,,,,0,6224000099902,,,2029-01-31,10,5.0000,,,,',
            'Rehearsal Bad Expired,,S,,,,,0,6224000099903,,BAD-3,2020-01-31,10,5.0000,,,,'
        )
        [System.IO.File]::WriteAllText($badCsv, (($bad -join "`n") + "`n"), (New-Object System.Text.UTF8Encoding($false)))
        $badImport = Invoke-Api -Uri "$ApiUrl/api/v1/catalog/import" -Method Post `
            -Headers $Headers -WebSession $web -TimeoutSec 120 -Form @{
            file = Get-Item $badCsv; kind = 'catalog'; dry_run = 'false'; branch_id = $branchId
        }
        foreach ($rejected in @($badImport.data.rejected)) {
            Write-Host "  rejected row $($rejected.row) $($rejected.trade_name): $(@($rejected.reasons) -join ', ')"
        }
        Assert ([bool]$badImport.data.aborted) 'a file with bad rows aborts the whole import (all-or-nothing)'
        Assert-RejectionsReported -Rejected $badImport.data.rejected -Expected 3
    }

    # Step 4 ends here. The marker belongs at the end of the step that earned it:
    # run 49308075900 passed the whole import and then died at step 5 with
    # "Rehearsal step completed out of order", because rebuilding the step sections
    # dropped this one line and nothing counted step 4 at all.
    Pass-Step

    # ------------------------------------------------------------------- 5. the sale
    Step 5 "a sale, and the arithmetic"
    $prereq = Get-StepPrereqFailure @()
    if ($prereq) {
        Skip-Step $prereq
    }
    else {
        try {
        # The Z is asserted as a delta across this rehearsal's own sale and refund in
        # step 8, so the reading has to be taken before the sale.
        $zBefore = Invoke-Api -Uri "$ApiUrl/api/v1/cashier/z-report?branch_id=$branchId" -Headers $Headers -WebSession $web -TimeoutSec 60
        $sale = Invoke-Api -Uri "$ApiUrl/api/v1/pos/sale" -Method Post -Headers $Headers -ContentType 'application/json' -Body (@{
            branch_id = $branchId
            payment_method = 'cash'
            tendered = 50.00
            lines = @(@{ barcode = '6224000000017'; quantity = 2 })
        } | ConvertTo-Json -Depth 5) -WebSession $web -TimeoutSec 60
        $total = [decimal]$sale.data.total
        Assert ($total -eq 50.00) "two units at 25.00 total 50.00 (got $total)"
        # [bool], because Assert's parameter is typed: PowerShell refuses to bind a
        # non-empty string to it, and run 49308075900 died here after the sale itself
        # had succeeded - a harness defect wearing the sale's clothes.
        Assert ([bool]$sale.data.invoice_number) "the sale carries an invoice number"
            Pass-Step
        }
        catch {
            if (-not $CollectFailures) { throw }
            Fail-Step $_.Exception.Message
        }
    }

    # ----------------------------------------------------------------- 6. the return
    Step 6 "a partial return"
    # Needs the sale's invoice id and line id: a return is against a sale that happened.
    $prereq = Get-StepPrereqFailure @(5)
    if ($prereq) {
        Skip-Step $prereq
    }
    else {
        try {
        $itemId = $sale.data.items[0].invoice_item_id
        $ret = Invoke-Api -Uri "$ApiUrl/api/v1/returns" -Method Post -Headers $Headers -ContentType 'application/json' -Body (@{
            original_invoice_id = $sale.data.invoice_id
            refund_method = 'cash'
            reason = 'rehearsal'
            lines = @(@{ invoice_item_id = $itemId; quantity = 1 })
        } | ConvertTo-Json -Depth 5) -WebSession $web -TimeoutSec 60
        Assert ([decimal]$ret.data.total -eq 25.00) "returning one unit refunds 25.00"
            Pass-Step
        }
        catch {
            if (-not $CollectFailures) { throw }
            Fail-Step $_.Exception.Message
        }
    }

    # ---------------------------------------------------------------- 7. the receipt
    Step 7 "the receipt"
    # Needs the sale's invoice id and number: the receipt is that invoice rendered.
    $prereq = Get-StepPrereqFailure @(5)
    if ($prereq) {
        Skip-Step $prereq
    }
    else {
        try {
        $receipt = Invoke-Api -Raw -Uri "$ApiUrl/api/v1/pos/invoices/$($sale.data.invoice_id)/receipt" -Headers $Headers -WebSession $web -TimeoutSec 60
        Assert ($receipt.StatusCode -eq 200) "the receipt renders"
        # Invoke-WebRequest hands back a string on PowerShell 7 and bytes on 5.1. This
        # line never ran before step 4 started passing, so it is proven here.
        $receiptText = if ($receipt.Content -is [byte[]]) {
            [System.Text.Encoding]::UTF8.GetString($receipt.Content)
        }
        else { [string]$receipt.Content }
        Assert ($receiptText -match [regex]::Escape($sale.data.invoice_number)) "the receipt carries the invoice number"
        Assert ($receiptText -match 'باراسيتامول') "the receipt carries Arabic, not mojibake"
            Pass-Step
        }
        catch {
            if (-not $CollectFailures) { throw }
            Fail-Step $_.Exception.Message
        }
    }

    # --------------------------------------------------------- 8. till, Z report
    Step 8 "till close and the Z report"
    # Needs the sale: the Z assertion is a delta across this run's own sale and refund.
    $prereq = Get-StepPrereqFailure @(5)
    if ($prereq) {
        Skip-Step $prereq
    }
    else {
        try {
        # A drawer is a cashier session, not a row in the till registry:
        # POST /api/v1/cashier/sessions/open, then .../{id}/close. Run 49319780057
        # invented /api/v1/tills/{id}/close, which does not exist, and got a 404 that
        # looked like a product failure and was a harness one.
        $session = Invoke-Api -Uri "$ApiUrl/api/v1/cashier/sessions/open" -Method Post -Headers $Headers `
            -ContentType 'application/json' -Body (@{ branch_id = $branchId; opening_float = 25.00 } | ConvertTo-Json) -WebSession $web -TimeoutSec 60
        Assert ([bool]$session.data.id) "a drawer was opened"
        # Counted cash matches the float that went in. The sale and the refund are a
        # separate delta; a discrepancy here would be the harness inventing one.
        $close = Invoke-Api -Uri "$ApiUrl/api/v1/cashier/sessions/$($session.data.id)/close" -Method Post -Headers $Headers `
            -ContentType 'application/json' -Body (@{ counted_cash = 25.00 } | ConvertTo-Json) -WebSession $web -TimeoutSec 60
        Assert ($null -ne $close.data) "the drawer closed and returned a session"

        $z = Invoke-Api -Uri "$ApiUrl/api/v1/cashier/z-report?branch_id=$branchId" -Headers $Headers -WebSession $web -TimeoutSec 60
        $zTotal = [decimal]$z.data.total_sales
        # net_total_sales, the field the Z report actually returns. The old line read
        # net_total, which does not exist, so both readings were null cast to 0 and
        # the assertion compared 0 with 0 - it failed for the wrong reason in run
        # 49338653270 and would have failed even with a working refund.
        $zNet = [decimal]$z.data.net_total_sales
        $zBeforeTotal = [decimal]$zBefore.data.total_sales
        $zBeforeNet = [decimal]$zBefore.data.net_total_sales
        # A delta, not the branch's absolute day total: a machine that already traded
        # today would otherwise assert an earlier run's 50.00 all over again. It is
        # still the arithmetic a cashier checks - the day moved by the sale and the
        # refund, and by nothing else.
        Assert (($zTotal - $zBeforeTotal) -eq 50.00) `
            "the Z report's total moved by the sale (before=$zBeforeTotal, after=$zTotal)"
        Assert (($zNet - $zBeforeNet) -eq 25.00) `
            "the Z report's net moved by sales minus the refund (before=$zBeforeNet, after=$zNet)"
            Pass-Step
        }
        catch {
            if (-not $CollectFailures) { throw }
            Fail-Step $_.Exception.Message
        }
    }

    # ------------------------------------------------------- 9. backup, restore
    Step 9 "backup, then restore into a fresh database"
    # Independent of steps 5-8 on purpose. A broken backup is its own defect, and a sale
    # that failed must not hide it. What it proves is smaller when the sale failed: the
    # restored database then holds less.
    $prereq = Get-StepPrereqFailure @()
    if ($prereq) {
        Skip-Step $prereq
    }
    else {
        try {
        $backup = Invoke-Api -Uri "$ApiUrl/api/v1/system/backup/create" -Method Post -Headers $Headers -WebSession $web -TimeoutSec (Get-RehearsalBudgetSeconds)
        $backupPath = $backup.data.file_name
        Assert ([bool]$backupPath) "a backup file was produced ($backupPath)"

        # The restore endpoint takes multipart form data with the owner password, a
        # fixed confirmation word and the backup file itself (routers/backup.py:147-149)
        # and checks CSRF. The previous call sent JSON {"file_name": ...}, which the
        # endpoint answers 422 to, so this step could never have passed. The backup
        # lands in the device's own backups directory, so the file is read from there
        # and uploaded as the endpoint expects.
        $backupFile = Join-Path $DataDir "backups\$backupPath"
        Assert (Test-Path $backupFile) "the backup file exists on disk ($backupFile)"
        # A restore stops the cluster, swaps the data directory and restarts it, so the
        # deadline is generous - but it is a deadline: without one this call waits
        # forever and the rehearsal dies in silence.
        $restore = Invoke-Api -Uri "$ApiUrl/api/v1/system/backup/restore" -Method Post -Headers $Headers -WebSession $web -TimeoutSec (Get-RehearsalBudgetSeconds) -Form @{
            password = $env:PHARMAOS_REHEARSAL_ADMIN_PASSWORD
            confirmation = 'RESTORE_BACKUP'
            file = Get-Item $backupFile
        }
        Assert ($null -ne $restore.data) "the restore completed"
            Pass-Step
        }
        catch {
            if (-not $CollectFailures) { throw }
            Fail-Step $_.Exception.Message
        }
    }

    # ------------------------------------------------- 10. the data survived intact
    Step 10 "the restored data is the data that was sold"
    # Needs the sale (the invoice must survive), the Z total read in step 8, and a
    # completed restore in step 9. Without all three there is nothing to compare.
    $prereq = Get-StepPrereqFailure @(5, 8, 9)
    if ($prereq) {
        Skip-Step $prereq
    }
    else {
        try {
        $health = Invoke-Api -Uri "$ApiUrl/api/v1/health" -TimeoutSec 30
        Assert ($health.data.status -eq 'ok') "the API is healthy after the restore"
        $zAfter = Invoke-Api -Uri "$ApiUrl/api/v1/cashier/z-report?branch_id=$branchId" -Headers $Headers -WebSession $web -TimeoutSec 60
        Assert ([decimal]$zAfter.data.total_sales -eq $zTotal) "the Z total is identical after the restore ($($zAfter.data.total_sales))"
        $saleAfter = Invoke-Api -Raw -Uri "$ApiUrl/api/v1/pos/invoices/$($sale.data.invoice_id)/receipt" -Headers $Headers -WebSession $web -TimeoutSec 60
        Assert ($saleAfter.StatusCode -eq 200) "the sold invoice still exists after the restore"
            Pass-Step
        }
        catch {
            if (-not $CollectFailures) { throw }
            Fail-Step $_.Exception.Message
        }
    }

    $RunCompleted = $true
}
catch {
    $FailureDetail = $_.Exception.Message
}
finally {
    # The rehearsal started the cluster (step 1) and the API (step 1), so it
    # stops both. Leaving them up held 18000 and 55433, and a second run in the
    # same session then died at pg_ctl start with the port already in use. Best
    # effort by design: the transcript and the exit code are the evidence, and a
    # failure to stop something must not replace them.
    try {
        Get-Process pharmaos-api -ErrorAction SilentlyContinue |
            Stop-Process -Force -ErrorAction SilentlyContinue
    }
    catch { Write-Warning "could not stop the API: $($_.Exception.Message)" }
    # CLEANUP REPORTS ITS OWN OUTCOME. On 51398973503 this block printed "WAIT pg_ctl-stop" and then
    # nothing: the result was piped to Out-Null, so the transcript could not say whether the cluster
    # stopped. A step whose cleanup fails and a step whose check fails printed the same verdict, and
    # they mean opposite things - the product may be fine and the harness wrong. So: the stop's exit
    # code, the status afterwards, and a named cleanup failure in the summary.
    try {
        if ($PgBin -and $PgData -and (Test-Path (Join-Path $PgData 'postmaster.pid'))) {
            # Capped like every other native call, and outside the budget: stopping
            # the server is cleanup, and it has to run even when the budget is spent.
            $stop = Invoke-NativeCapped -Executable (Join-Path $PgBin 'pg_ctl.exe') `
                -Arguments ('-D "{0}" stop -m fast' -f $PgData) `
                -Operation 'pg_ctl-stop' -TimeoutSeconds 60 -NoBudget
            if ($stop.ExitCode -eq 0) {
                Write-Host "  OK   cleanup: the cluster is stopped (pg_ctl stop exited 0)" -ForegroundColor Green
            }
            else {
                $CleanupFailures += "pg_ctl stop exited $($stop.ExitCode)"
                Write-Host "  WARN cleanup: pg_ctl stop exited $($stop.ExitCode) - the cluster may still be running" -ForegroundColor Yellow
            }
            $statusAfter = Invoke-NativeCapped -Executable (Join-Path $PgBin 'pg_ctl.exe') `
                -Arguments ('-D "{0}" status' -f $PgData) `
                -Operation 'pg_ctl-status-after-stop' -TimeoutSeconds 30 -NoBudget
            Write-Host "  cleanup: pg_ctl status after the stop exited $($statusAfter.ExitCode) (3 = not running, which is what a clean stop leaves)" -ForegroundColor Gray
            if ($statusAfter.ExitCode -ne 3 -and $stop.ExitCode -eq 0) {
                $CleanupFailures += "the cluster is still running after a stop that reported success"
            }
        }
        else {
            Write-Host "  cleanup: no cluster was running under this data directory, so there was nothing to stop" -ForegroundColor Gray
        }
    }
    catch {
        $CleanupFailures += "the stop raised: $($_.Exception.Message)"
        Write-Warning "could not stop PostgreSQL: $($_.Exception.Message)"
    }

    # Cancellation may reach finally without reaching catch. Success is earned
    # only after the last explicit pass and an uninterrupted run to the end.
    $Succeeded = $RunCompleted -and ($PassedSteps.Count -eq $ExpectedSteps)
    $totalSeconds = [math]::Round(((Get-Date) - $RunStartedAt).TotalSeconds, 1)
    Write-Host "`n  rehearsal wall clock: ${totalSeconds}s" -ForegroundColor Cyan
    if ($Succeeded) {
        Write-Host "`n=== every step passed ($ExpectedSteps/$ExpectedSteps) ===" -ForegroundColor Green
        Write-Host "  licence used: a PRE-ISSUED DEV licence activated by this run; no customer licence exists yet." -ForegroundColor Yellow
    }
    elseif ($StoppedFor) {
        # A RUN THAT STOPPED FOR A STATED REASON, WITH ITS SUBJECT NAMED. Not green, not red: the steps
        # that ran passed, and the ones behind the stop were never asked.
        $measured = $PassedSteps.Count
        $notMeasured = $ExpectedSteps - $measured - $UnprovenSteps.Count
        Write-Host "`n=== rehearsal INCOMPLETE: $measured measured and passed, $($UnprovenSteps.Count) unproven, $notMeasured not measured ===" -ForegroundColor Yellow
        Write-Host "  REASON: $StoppedFor" -ForegroundColor Yellow
        Write-Host "  MEASURED AND PASSED: step(s) $(($PassedSteps | Sort-Object) -join ', ')" -ForegroundColor Green
        Write-Host "  UNPROVEN: step(s) $(($UnprovenSteps | Sort-Object) -join ', ') - declared untested, not failed" -ForegroundColor Yellow
        Write-Host "  NOT MEASURED: $(($ExpectedSteps - 1) - $measured - $UnprovenSteps.Count + 1) step(s) behind the stop - nothing in this run says anything about them" -ForegroundColor Yellow
        Write-Host "  This is not a green run and it is not a red one: what ran, passed. Do not read the count as failures." -ForegroundColor Yellow
    }
    elseif ($RunCompleted -and $UnprovenSteps.Count -gt 0) {
        # Neither a pass nor a failure: the steps that ran are proven, and the ones
        # listed here were not tested at all. Calling this green would be exactly
        # the lie this file exists to prevent.
        Write-Host "`n=== rehearsal INCOMPLETE: $($PassedSteps.Count)/$ExpectedSteps proven, $($UnprovenSteps.Count) UNPROVEN (step $($UnprovenSteps -join ', ')) ===" -ForegroundColor Yellow
        Write-Host "  UNPROVEN: licence activation was NOT tested. Nothing in this run says the licence path works." -ForegroundColor Yellow
        Write-Host "  The other $($PassedSteps.Count) steps are proven on this device." -ForegroundColor Yellow
    }
    elseif ($CollectFailures -and ($FailedSteps.Count -gt 0 -or $NotRunSteps.Count -gt 0)) {
        # One block, in step order, so a diagnostic pass hands back every defect it
        # found instead of the first one. It says what it is: this is not the gate.
        Write-Host "`n=== DIAGNOSTIC PASS: every failure between step 5 and step 10, collected (NOT the gate) ===" -ForegroundColor Yellow
        foreach ($i in 5..10) {
            $label = "STEP $i"
            if ($PassedSteps -contains $i) {
                Write-Host ("  {0}  PASS" -f $label) -ForegroundColor Green
            }
            elseif ($FailedSteps -contains $i) {
                Write-Host ("  {0}  FAIL  {1}" -f $label, $StepFailures[$i]) -ForegroundColor Red
            }
            elseif ($NotRunSteps -contains $i) {
                Write-Host ("  {0}  NOT RUN  {1}" -f $label, $StepSkips[$i]) -ForegroundColor Yellow
            }
            else {
                Write-Host ("  {0}  DID NOT REACH  (the run ended before this step)" -f $label) -ForegroundColor Yellow
            }
        }
        Write-Host "  steps 0-4 in this pass: $(if ($PassedSteps.Count -gt 0) { 'see PASS lines above' } else { 'none' })" -ForegroundColor Yellow
        Write-Host "  This pass proves nothing on its own: the strict run is the gate." -ForegroundColor Yellow
    }
    else {
        Write-Host "`n=== rehearsal FAILED at $CurrentStep ($($PassedSteps.Count)/$ExpectedSteps passed) ===" -ForegroundColor Red
        Write-Host "  $FailureDetail" -ForegroundColor Red
        # WHICH CHECK. Without this the transcript gives a verdict and no subject: step 1 on
        # 51398973503 printed ten OK lines and then a type error, and nothing said what the step was
        # in the middle of asserting when it died.
        $lastCheck = if ($CurrentCheck) { $CurrentCheck } else { 'none - the failure did not come from a check' }
        Write-Host "  the last check attempted: $lastCheck" -ForegroundColor Red
        if ($CleanupFailures.Count -gt 0) {
            Write-Host "  AND THE CLEANUP FAILED TOO: $($CleanupFailures -join '; ')" -ForegroundColor Yellow
            Write-Host "    A failed check is a product verdict; a failed cleanup is a harness verdict. This run has both, so fix the harness before reading the product one." -ForegroundColor Yellow
        }
        else {
            Write-Host "  the cleanup itself succeeded, so this verdict is about the step and not about the harness" -ForegroundColor Gray
        }
        # The cluster's own log is the only witness to what the server did with the stop, and it
        # otherwise stays on a runner that is about to be deleted.
        if ($PgLog -and (Test-Path -LiteralPath $PgLog)) {
            Write-Host "  pg.log, last 20 lines:" -ForegroundColor Gray
            Get-Content -LiteralPath $PgLog -Tail 20 -ErrorAction SilentlyContinue |
                ForEach-Object { Write-Host "    $_" -ForegroundColor Gray }
        }
        else {
            Write-Host "  pg.log: not found at '$PgLog', so the server's own account of the stop is not in this transcript" -ForegroundColor Gray
        }
    }
    Stop-Transcript | Out-Null
}
if (-not $Succeeded) { exit 1 }
