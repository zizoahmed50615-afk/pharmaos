# Verify-TillGateway.ps1 - the acceptance script for the till gateway (design §6/§7).
#
# The half that only needs this box runs always and changes nothing. The half that
# drives the API is behind -AllowServiceInterruption, because it creates and revokes
# a test till and turns LAN access off for a few seconds: on a live install that
# refuses real counters while it runs, which is fine on a test box and not fine at
# 6pm in a pharmacy.
#
#   # read-only half
#   powershell -ExecutionPolicy Bypass -File installer\verify\Verify-TillGateway.ps1
#
#   # the whole acceptance run on a test box
#   powershell -ExecutionPolicy Bypass -File installer\verify\Verify-TillGateway.ps1 `
#       -AdminUser owner -AllowServiceInterruption
#
# What it cannot decide here (printed as RAW): whether a real second device is
# refused once its till is revoked, and the commit-failure window (it needs a
# database intervention, and the recipe is printed).

param(
    [string]$Root,
    [string]$BaseUrl = 'http://127.0.0.1:8000',
    [string]$AdminUser,
    [string]$AdminPassword,
    [string]$TestTillAddress = '192.0.2.77',
    [int]$GatewayPort = 9443,
    [switch]$AllowServiceInterruption,
    # Proves the TG.5 split in both directions without a device: planted states, both halves.
    [switch]$SelfTestTg5
)

. (Join-Path $PSScriptRoot 'Verify-Common.ps1')
# The one ACL write test, shared with the installer. The copy that used to live here was the copy
# that was never corrected, and it failed a correct read-and-execute ACL at defffda2.
. (Join-Path $PSScriptRoot '..\till-gateway\AclWriteTest.ps1')

# ---------------------------------------------------------------------------
# TG.5 IS TWO FACTS, SPLIT THE WAY TG.7 IS SPLIT BELOW.
#
# WHY IT HAD TO SPLIT. TG.5 asked "is Caddyfile.tills present with an allowlist, or is LAN
# access off", and a fresh install answered neither: the file does not exist. It cannot
# exist there. The installer stops the API and never starts it (install-steps.ps1:81), the
# gateway is off by default (TILL_GATEWAY_ENABLED=false, installer/README.md), and
# till_gateway_service.apply() refuses before writing anything while that flag is false.
# The switch mirror till-gateway.json is written only by read_lan_access(persist=True),
# reached from apply() and from the admin switch, both behind the same flag. So on a
# default install the config and the mirror are both absent BY DESIGN, and TG.5 read that
# as a defect: measured on run 52647466854 (integration c65ab89, and on b795ed4 before
# it), actual=missing, detail "switch value: absent".
#
# THE FIX IS NOT TO SHIP THE FILE. Writing it from the installer makes a second writer of
# the file that decides which tills reach the API - install-steps.ps1 refuses it on the
# record - and passing TG.5 that way also needs till-gateway.json, the mirror of a database
# row that does not exist yet. A fabricated switch state is the thing this check was
# rewritten to stop: "Existence used to stand in for off here, which reported LAN access
# off on any device that had ever used the switch."
#
# SO: TG.5a names the closed-device fact, TG.5b names the open-device fact, and each is
# decided only in the state where it means something. THE OLD PROTECTION SURVIVES: a config
# that admits tills while the switch is not on fails TG.5a, an unreadable switch fails
# TG.5a, and an open switch without a real allowlist fails TG.5b. -SelfTestTg5 plants eight
# states and requires both halves to pass where they should and go red where they must.
# ---------------------------------------------------------------------------
# THE SUMMARY LINE CARRIES THE COUNT OF WHAT WAS DECIDED, NOT ONLY WHAT PASSED. A gate that
# exits 2 (nothing failed, some facts undecided) reads as green in a job log, and "5 passed"
# next to two undecided facts is the shape of a record that asserts a state the tree does not
# have. So every summary this script prints starts with "TG DECIDED: X of Y checks decided,
# Z undecided (RAW): ..." - one line a person can quote without opening the log.
function Write-TgSummary {
    # @($list) on a generic List throws "Argument types do not match" under StrictMode (PS 7.4);
    # the pipe form enumerates it.
    $all = @($script:Results | ForEach-Object { $_ })
    $raw = @($all | Where-Object { $_.Verdict -eq 'RAW' } | ForEach-Object { $_.Id })
    $decided = $all.Count - $raw.Count
    $list = if ($raw.Count -gt 0) { $raw -join ', ' } else { 'none' }
    Write-Output ('TG DECIDED: {0} of {1} checks decided, {2} undecided (RAW): {3}' -f $decided, $all.Count, $raw.Count, $list)
    Write-Summary -Gate 'TG'
}

function Get-Tg5Verdict {
    param([string]$ConfigText, [string]$LanSwitch)

    $exists = $ConfigText.Length -gt 0
    $admits = $ConfigText -match '@tills\s+remote_ip'
    $switchOn = $LanSwitch -eq 'enabled'
    $switchUnreadable = ($LanSwitch -eq 'unreadable') -or ($LanSwitch -eq 'unknown')
    $closedWord = 'LAN access ' + $LanSwitch

    $fresh = [pscustomobject]@{
        Applies  = $false
        Pass     = $false
        Actual   = ''
        Expected = 'no Caddyfile that admits tills, and LAN access not on'
    }
    $open = [pscustomobject]@{
        Applies  = $false
        Pass     = $false
        Actual   = ''
        Expected = 'LAN access on and Caddyfile.tills admitting tills by allowlist'
    }

    if ($switchOn) {
        $open.Applies = $true
        $open.Actual = if (-not $exists) { 'LAN access on with no Caddyfile' }
                       elseif ($admits) { 'allowlist present' }
                       else { 'Caddyfile present without an allowlist' }
        $open.Pass = ($exists -and $admits)
    }
    else {
        $fresh.Applies = $true
        if ($switchUnreadable) {
            $fresh.Actual = 'switch unreadable, so the closed state cannot be certified'
            $fresh.Pass = $false
        }
        elseif ($exists -and $admits) {
            $fresh.Actual = 'a Caddyfile admits tills while ' + $closedWord
            $fresh.Pass = $false
        }
        elseif ($exists) {
            $fresh.Actual = 'no Caddyfile that admits tills, ' + $closedWord
            $fresh.Pass = $true
        }
        else {
            $fresh.Actual = 'no Caddyfile, ' + $closedWord
            $fresh.Pass = $true
        }
    }
    [pscustomobject]@{ Fresh = $fresh; Open = $open }
}

if ($SelfTestTg5) {
    # A SPLIT THAT ONLY PROVES THE GREEN DIRECTION HAS REMOVED A CHECK. Each case below names
    # the verdict both halves must reach; the planted ones are the states the old TG.5 existed
    # to refuse, and they have to refuse them through the half that owns the fact.
    $allowlisted = "@tills remote_ip 10.0.0.0/24`n"
    $closed = "# generated, closed`n:9443 {`n  respond 404`n}`n"
    $cases = @(
        @{ Name = 'fresh device: no file, no switch';                      Config = '';           Switch = 'absent';     FreshPass = $true;  OpenApplies = $false; OpenPass = $false },
        @{ Name = 'fresh device with a closed config';                     Config = $closed;      Switch = 'absent';     FreshPass = $true;  OpenApplies = $false; OpenPass = $false },
        @{ Name = 'PLANTED: config admits tills, switch absent';           Config = $allowlisted; Switch = 'absent';     FreshPass = $false; OpenApplies = $false; OpenPass = $false },
        @{ Name = 'PLANTED: config admits tills, switch disabled';         Config = $allowlisted; Switch = 'disabled';   FreshPass = $false; OpenApplies = $false; OpenPass = $false },
        @{ Name = 'PLANTED: switch unreadable';                            Config = '';           Switch = 'unreadable'; FreshPass = $false; OpenApplies = $false; OpenPass = $false },
        @{ Name = 'switch on with a real allowlist';                       Config = $allowlisted; Switch = 'enabled';    FreshPass = $false; OpenApplies = $true;  OpenPass = $true },
        @{ Name = 'PLANTED: switch on with no config';                     Config = '';           Switch = 'enabled';    FreshPass = $false; OpenApplies = $true;  OpenPass = $false },
        @{ Name = 'PLANTED: switch on, config without an allowlist';       Config = $closed;      Switch = 'enabled';    FreshPass = $false; OpenApplies = $true;  OpenPass = $false }
    )
    $bad = 0
    foreach ($case in $cases) {
        $v = Get-Tg5Verdict -ConfigText $case.Config -LanSwitch $case.Switch
        $ok = ($v.Fresh.Pass -eq $case.FreshPass) -and
              ($v.Open.Applies -eq $case.OpenApplies) -and
              ($v.Open.Pass -eq $case.OpenPass)
        if (-not $ok) { $bad++ }
        $freshWord = if (-not $v.Fresh.Applies) { 'RAW' } elseif ($v.Fresh.Pass) { 'PASS' } else { 'FAIL' }
        $openWord = if (-not $v.Open.Applies) { 'RAW' } elseif ($v.Open.Pass) { 'PASS' } else { 'FAIL' }
        Write-Host ("{0}  {1}  -> TG.5a {2} ({3}) | TG.5b {4} ({5})" -f `
                $(if ($ok) { 'OK  ' } else { 'FAIL' }), $case.Name, $freshWord, $v.Fresh.Actual, $openWord, $v.Open.Actual)
    }
    if ($bad -gt 0) {
        Write-Host ("{0} case(s) did not reach the verdict they must reach" -f $bad)
        exit 1
    }
    Write-Host ("all {0} cases matched: both halves pass where they should and both go red on the planted states" -f $cases.Count)
    exit 0
}


$p = Get-PharmaOsPaths -Root $Root
$helperDir = Join-Path $p.Root 'till-gateway'
$helperCmd = Join-Path $helperDir 'pharmaos-till-gateway.cmd'
$helperPs1 = Join-Path $helperDir 'pharmaos-till-gateway.ps1'
$configPath = Join-Path $p.CaddyDir 'Caddyfile.tills'
$switchPath = Join-Path $p.CaddyDir 'till-gateway.json'
$caddyExe = Join-Path $p.CaddyDir 'caddy.exe'
$systemSid = 'S-1-5-18'
$adminsSid = 'S-1-5-32-544'
$usersSid = 'S-1-5-32-545'

Write-Output ('GATE TG on ' + $p.Root)

function Get-ConfigText {
    if (-not (Test-Path -LiteralPath $configPath -PathType Leaf)) { return '' }
    return (Get-Content -LiteralPath $configPath -Raw)
}

# The principals a shared pharmacy PC shares with everybody. An Allow ACE naming one of them on
# the caddy folder or on Caddyfile.tills is the gateway token handed to every local account.
$broadSids = @('S-1-5-32-545', 'S-1-5-11', 'S-1-1-0')

function Get-BroadAce {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path)) { return @() }
    $acl = Get-Acl -LiteralPath $Path
    return @($acl.Access | Where-Object {
            $_.AccessControlType -eq 'Allow' -and
            ($broadSids -contains $_.IdentityReference.Translate([Security.Principal.SecurityIdentifier]).Value)
        } | ForEach-Object { $_.IdentityReference.Value + ':' + $_.FileSystemRights })
}

function Get-AceList {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path)) { return 'missing' }
    $acl = Get-Acl -LiteralPath $Path
    return (@($acl.Access | ForEach-Object {
                $_.AccessControlType.ToString().Substring(0, 4) + ' ' + $_.IdentityReference.Value + ':' + $_.FileSystemRights
            }) -join ' | ')
}

function Get-WritableByUsers {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path)) { return @() }
    $acl = Get-Acl -LiteralPath $Path
    return @($acl.Access | Where-Object {
            $sid = $_.IdentityReference.Translate([Security.Principal.SecurityIdentifier]).Value
            $byAnyone = ($sid -eq $usersSid) -or ($sid -eq 'S-1-1-0') -or ($sid -eq 'S-1-5-11')
            # A read-and-execute grant is not writable. The predicate is AclWriteTest.ps1's, one copy,
            # proved by installer/verify/Test-Acl-WriteTest.ps1 before this gate runs.
            $canChange = Test-RightsCanChange -Rights $_.FileSystemRights
            $byAnyone -and $canChange
        })
}

# ---------------------------------------------------------------------------
# 1 - the helper is installed where the API looks for it, and cannot be edited
# ---------------------------------------------------------------------------

$cmdExists = Test-Path -LiteralPath $helperCmd -PathType Leaf
Write-Check -Id 'TG.1' -Name 'helper-installed' -Expected ($helperCmd + ' present') `
    -Actual $(if ($cmdExists) { 'present' } else { 'missing' }) -Pass $cmdExists `
    -Detail 'without it a change that moves the allowlist is refused (E-TIL-001, 503)'
$ps1Exists = Test-Path -LiteralPath $helperPs1 -PathType Leaf
Write-Check -Id 'TG.2' -Name 'helper-script-present' -Expected ($helperPs1 + ' present') `
    -Actual $(if ($ps1Exists) { 'present' } else { 'missing' }) -Pass $ps1Exists

$writable = @()
foreach ($file in @($helperCmd, $helperPs1)) { $writable += @(Get-WritableByUsers -Path $file) }
$noWrite = $writable.Count -eq 0
Write-Check -Id 'TG.3' -Name 'helper-not-writable-by-users' -Expected 'Users: read and execute only' `
    -Actual $(if ($noWrite) { 'read and execute only' } else { (@($writable | ForEach-Object { $_.FileSystemRights }) -join ',') }) `
    -Pass $noWrite -Detail 'the helper runs as the app account: an account that can edit it can run anything as that account'

$dirWritable = @(Get-WritableByUsers -Path $helperDir)
$dirSafe = $dirWritable.Count -eq 0
Write-Check -Id 'TG.4' -Name 'helper-folder-not-writable' -Expected 'Users: no write' -Actual $(if ($dirSafe) { 'none' } else { (@($dirWritable | ForEach-Object { $_.FileSystemRights }) -join ',') }) `
    -Pass $dirSafe -Detail 'Modify on the folder carries delete-child, which removes the helper whatever the file ACL says'

# ---------------------------------------------------------------------------
# 2 - the generated config is real, valid, and the gateway serves it
# ---------------------------------------------------------------------------

$configText = Get-ConfigText
$configExists = $configText.Length -gt 0
$admitsTills = $configText -match '@tills\s+remote_ip'
# NOT RUN ON WINDOWS HERE. The block below was parsed and exercised against five
# switch files (disabled, enabled, garbage, no key, missing) with PowerShell 7.4.6
# on Linux; the gate as a whole still has to be executed on a Windows device.
# The switch is the VALUE in the file, never the file's existence: the mirror is
# written for "enabled" too, and since the database became the authority it is
# written on the first apply as well. Existence used to stand in for "off" here,
# which reported LAN access off on any device that had ever used the switch.
$lanSwitch = 'absent'
if (Test-Path -LiteralPath $switchPath -PathType Leaf) {
    try {
        $parsed = Get-Content -LiteralPath $switchPath -Raw | ConvertFrom-Json
        $lanSwitch = [string]$parsed.lan_access
        if ([string]::IsNullOrWhiteSpace($lanSwitch)) { $lanSwitch = 'unknown' }
    } catch {
        # Unreadable is not "off" and not "on": the gate names it and fails below,
        # because a switch it cannot read is a switch it cannot certify.
        $lanSwitch = 'unreadable'
    }
}
$lanOff = ($lanSwitch -eq 'disabled')
# TWO ROWS, EACH NAMING ITS OWN FACT, so a red says which one is missing instead of "TG.5".
$tg5 = Get-Tg5Verdict -ConfigText $configText -LanSwitch $lanSwitch
if ($tg5.Fresh.Applies) {
    Write-Check -Id 'TG.5a' -Name 'gateway-closed-on-a-fresh-device' -Expected $tg5.Fresh.Expected `
        -Actual $tg5.Fresh.Actual -Pass $tg5.Fresh.Pass -Detail ('switch value: ' + $lanSwitch)
}
else {
    Write-Raw -Id 'TG.5a' -Name 'gateway-closed-on-a-fresh-device' -Text ('not applicable: LAN access is ' + $lanSwitch + '; TG.5b decides this device')
}
if ($tg5.Open.Applies) {
    Write-Check -Id 'TG.5b' -Name 'gateway-config-with-allowlist' -Expected $tg5.Open.Expected `
        -Actual $tg5.Open.Actual -Pass $tg5.Open.Pass -Detail ('switch value: ' + $lanSwitch)
}
else {
    Write-Raw -Id 'TG.5b' -Name 'gateway-config-with-allowlist' -Text ('not applicable: LAN access is ' + $lanSwitch + '; it runs after the switch is opened from inside the product')
}

# NO CONFIG, NOTHING TO VALIDATE. Asking caddy to validate a file that does not exist is not a
# red about the config; it is the fresh-device state TG.5a already certifies. Measured on run
# 52651392250: this line ran caddy against a missing Caddyfile and the script died here.
if (-not $configExists) {
    Write-Raw -Id 'TG.6' -Name 'gateway-config-validates' -Text 'no Caddyfile to validate: this device has never generated one (TG.5a/TG.5b decide the surface)'
}
elseif (Test-Path -LiteralPath $caddyExe -PathType Leaf) {
    # WINDOWS POWERSHELL 5.1 TURNS A NATIVE COMMAND'S STDERR INTO A TERMINATING ERROR even with
    # 2>&1 while $ErrorActionPreference is Stop. caddy writes "Error: reading config from file" to
    # stderr, and on run 52651392250 that killed the script at this line: TG.7a and TG.8 never ran,
    # and the exit code said 1 for a device that had nothing to validate. A validator that cannot
    # report "invalid" is not a validator, so the preference is scoped to this one call.
    $savedEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $validate = & $caddyExe validate --config $configPath --adapter caddyfile 2>&1
        $valid = $LASTEXITCODE -eq 0
    }
    finally {
        $ErrorActionPreference = $savedEap
    }
    $said = (@($validate | ForEach-Object { "$_" } | Select-Object -First 3) -join ' | ')
    Write-Check -Id 'TG.6' -Name 'gateway-config-validates' -Expected 'caddy validate exits 0' `
        -Actual $(if ($valid) { 'exit 0' } else { 'exit ' + $LASTEXITCODE + ': ' + $said }) -Pass $valid
}
else {
    Write-Raw -Id 'TG.6' -Name 'gateway-config-validates' -Text ($caddyExe + ' is missing, so the config could not be validated here')
}

$client = New-Object System.Net.Sockets.TcpClient
$listening = $false
try {
    $client.Connect('127.0.0.1', $GatewayPort)
    $listening = $client.Connected
} catch {
    $listening = $false
} finally {
    $client.Dispose()
}
# TG.7 IS TWO STATES, NOT ONE CHECK, and one check could only say the wrong thing about
# one of them. A fresh install has LAN access OFF by design: the port must REFUSE, and
# that is the product working, not failing. Measured 21 Dec, run 50757850015: TG.7 read
# FAIL "refused" on a box whose switch was absent - a red about a product behaving
# correctly. So the off state gets its own check and the on state keeps the old meaning.
# The expectation did not move; it was split, because it named two different facts.
#
# THE CLOSED BRANCH IS "THE SWITCH IS NOT ON", NOT "THE SWITCH SAYS disabled". A fresh
# device has no switch file at all, and under the old condition it fell through to the RAW
# line below: no config (TG.5a's fact) and no port check either, so a device that had never
# enabled the gateway had nobody certify that :9443 refuses. That is the same hole TG.5
# had, one check over. A device that has never been enabled must still refuse the port, and
# that is a fact to certify rather than a state to skip.
if ($lanSwitch -ne 'enabled') {
    Write-Check -Id 'TG.7a' -Name 'gateway-closed-when-lan-not-on' -Expected ('LAN access not on and :' + $GatewayPort + ' refuses') `
        -Actual $(if ($listening) { (':' + $GatewayPort + ' accepts with LAN access ' + $lanSwitch) } else { 'refused' }) -Pass (-not $listening)
} elseif ($admitsTills) {
    Write-Check -Id 'TG.7b' -Name 'gateway-serving-when-lan-on' -Expected ('LAN access on and :' + $GatewayPort + ' accepts') `
        -Actual $(if ($listening) { 'connected' } else { 'refused' }) -Pass $listening
} else {
    Write-Raw -Id 'TG.7' -Name 'gateway-listening' -Text ('neither state is provable here: switch=' + $lanSwitch + ', listening=' + $listening)
}

# THE GATEWAY TOKEN IS IN THIS FOLDER, SO THIS IS A CHECK, NOT A JUDGEMENT CALL. TG.8 used to print
# the ACL and ask a human, and on a shared pharmacy PC "a human will decide" meant nobody did: the
# installer granted Users Modify with inheritance, so any local account could read Caddyfile.tills
# and the token in it. The verdict is now mechanical - no Allow ACE naming Users, Authenticated
# Users or Everyone on the folder or on the config, whatever rights it carries.
$broadAces = @(
    @(Get-BroadAce -Path $p.CaddyDir | ForEach-Object { 'caddy\ ' + $_ })
    @(Get-BroadAce -Path $configPath | ForEach-Object { 'Caddyfile.tills ' + $_ })
)
$tg8Pass = ($broadAces.Count -eq 0)
Write-Check -Id 'TG.8' -Name 'gateway-secret-not-readable-by-users' `
    -Expected 'no Users/Authenticated Users/Everyone ACE on caddy\ or Caddyfile.tills' `
    -Actual $(if ($tg8Pass) { 'none; caddy\: ' + (Get-AceList -Path $p.CaddyDir) } else { $broadAces -join ' ; ' }) `
    -Pass $tg8Pass `
    -Detail 'the config carries the gateway token; SYSTEM, Administrators and the account the install ran as are the only principals'

# ---------------------------------------------------------------------------
# 3 - the API half (needs -AdminUser and -AllowServiceInterruption)
# ---------------------------------------------------------------------------

if (-not $AdminUser) {
    Write-Raw -Id 'TG.9' -Name 'api-checks' -Text 'pass -AdminUser (and -AllowServiceInterruption on a test box) to run add-till, revoke, last-till 409, helper-missing, LAN access off/on, restart'
    Write-Raw -Id 'TG.10' -Name 'revoked-device-probe' -Text 'from the revoked device: open https://<server-lan-ip>:9443/ and expect 404 (not the app, not a login page)'
    Write-Raw -Id 'TG.11' -Name 'commit-failure' -Text 'see the recipe at the end of this script'
    Write-TgSummary
}

if (-not $AllowServiceInterruption) {
    Write-Output 'REFUSED: the API half creates and revokes a till and turns LAN access off for a few seconds.'
    Write-Output '  On a live install that refuses real counters. Re-run with -AllowServiceInterruption on a test box.'
    Write-Raw -Id 'TG.9' -Name 'api-checks' -Text 'not run: -AllowServiceInterruption was not given'
    Write-TgSummary
}

if (-not $AdminPassword) {
    $secure = Read-Host -Prompt ('Password for PharmaOS user ' + $AdminUser) -AsSecureString
    $AdminPassword = [Runtime.InteropServices.Marshal]::PtrToStringAuto(
        [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure))
}

$script:Session = $null
$script:Csrf = ''

function Invoke-Api {
    param([string]$Method, [string]$Path, $Body, [switch]$NoCsrf)
    $params = @{
        Uri         = ($BaseUrl + $Path)
        Method      = $Method
        WebSession  = $script:Session
        ContentType = 'application/json'
        ErrorAction = 'Stop'
    }
    if (-not $NoCsrf) { $params['Headers'] = @{ 'X-CSRF-Token' = $script:Csrf } }
    if ($null -ne $Body) { $params['Body'] = ($Body | ConvertTo-Json -Depth 6) }
    try {
        $response = Invoke-RestMethod @params
        return [pscustomobject]@{ Status = 200; Body = $response; Message = '' }
    } catch {
        $status = 0
        $message = $_.Exception.Message
        try {
            if ($_.ErrorDetails.Message) { $message = $_.ErrorDetails.Message }
            if ($_.Exception.Response) { $status = [int]$_.Exception.Response.StatusCode }
        } catch {
            # keep the plain message
        }
        return [pscustomobject]@{ Status = $status; Body = $null; Message = $message }
    }
}

$script:Session = New-Object Microsoft.PowerShell.Commands.WebRequestSession
$login = Invoke-Api -Method 'POST' -Path '/api/v1/auth/login' -NoCsrf -Body @{ username = $AdminUser; password = $AdminPassword }
$csrfCookie = @($script:Session.Cookies.GetCookies($BaseUrl) | Where-Object { $_.Name -eq 'csrf_token' })
if ($login.Status -ne 200 -or $csrfCookie.Count -eq 0) {
    Write-Check -Id 'TG.9' -Name 'api-login' -Expected '200 with a csrf_token cookie' `
        -Actual ('status ' + $login.Status + ' ' + $login.Message) -Pass $false
    Write-TgSummary
}
$script:Csrf = $csrfCookie[0].Value
Write-Check -Id 'TG.9' -Name 'api-login' -Expected '200 with a csrf_token cookie' -Actual '200, csrf cookie present' -Pass $true

$branches = Invoke-Api -Method 'GET' -Path '/api/v1/branches'
$branchList = @()
if ($branches.Body) {
    if ($branches.Body.data.items) { $branchList = @($branches.Body.data.items) }
    elseif ($branches.Body.data) { $branchList = @($branches.Body.data) }
}
if ($branchList.Count -eq 0) {
    Write-Check -Id 'TG.10' -Name 'branch-available' -Expected 'at least one branch' -Actual 'none' -Pass $false
    Write-TgSummary
}
$branchId = $branchList[0].id

$before = Get-ConfigText
$created = Invoke-Api -Method 'POST' -Path '/api/v1/tills' -Body @{ branch_id = $branchId; client_address = $TestTillAddress; label = 'TG acceptance' }
$tillId = $null
if ($created.Body -and $created.Body.data) { $tillId = $created.Body.data.id }
$admitted = (Get-ConfigText) -match [regex]::Escape($TestTillAddress)
Write-Check -Id 'TG.10' -Name 'add-till-reaches-the-edge' -Expected ($TestTillAddress + ' in the config after the create') `
    -Actual $(if ($admitted) { 'present' } else { 'absent (status ' + $created.Status + ': ' + $created.Message + ')' }) -Pass ($created.Status -eq 200 -and $admitted)

if ($tillId) {
    $revoked = Invoke-Api -Method 'PATCH' -Path ('/api/v1/tills/' + $tillId) -Body @{ is_active = $false }
    $gone = -not ((Get-ConfigText) -match [regex]::Escape($TestTillAddress))
    Write-Check -Id 'TG.11' -Name 'revoke-leaves-the-edge' -Expected ($TestTillAddress + ' gone from the config') `
        -Actual $(if ($gone) { 'gone' } else { 'still admitted' }) -Pass ($revoked.Status -eq 200 -and $gone)
}

# the last active till cannot be revoked: the edge would have nothing to serve
$active = Invoke-Api -Method 'GET' -Path '/api/v1/tills'
$activeTills = @()
if ($active.Body -and $active.Body.data.items) { $activeTills = @($active.Body.data.items | Where-Object { $_.is_active }) }
if ($activeTills.Count -eq 1) {
    $last = Invoke-Api -Method 'PATCH' -Path ('/api/v1/tills/' + $activeTills[0].id) -Body @{ is_active = $false }
    $refused = ($last.Status -eq 409) -and ($last.Message -match 'E-TIL-001')
    Write-Check -Id 'TG.12' -Name 'last-till-refused' -Expected '409 E-TIL-001' -Actual ('status ' + $last.Status) -Pass $refused
} else {
    Write-Raw -Id 'TG.12' -Name 'last-till-refused' -Text ('needs exactly one active till on this box; found ' + $activeTills.Count)
}

# the helper missing means the change is refused now, not written and left to rot
$stash = $helperPs1 + '.tg-stash'
$configBeforeHelperTest = Get-ConfigText
try {
    Move-Item -LiteralPath $helperPs1 -Destination $stash -Force
    $refusedMissing = Invoke-Api -Method 'POST' -Path '/api/v1/tills' -Body @{ branch_id = $branchId; client_address = '192.0.2.78'; label = 'TG helper missing' }
    $untouched = (Get-ConfigText) -eq $configBeforeHelperTest
    $ok = ($refusedMissing.Status -eq 503) -and $untouched
    Write-Check -Id 'TG.13' -Name 'helper-missing-refuses-the-change' -Expected '503 and the config untouched' `
        -Actual ('status ' + $refusedMissing.Status + ', config ' + $(if ($untouched) { 'untouched' } else { 'changed' })) -Pass $ok
} finally {
    if (Test-Path -LiteralPath $stash) { Move-Item -LiteralPath $stash -Destination $helperPs1 -Force }
}

# serving nobody is an administrative action, and it is reversible
$off = Invoke-Api -Method 'POST' -Path '/api/v1/tills/lan-access' -Body @{ enabled = $false }
$servesNobody = -not ((Get-ConfigText) -match '@tills\s+remote_ip')
Write-Check -Id 'TG.14' -Name 'lan-access-off-serves-nobody' -Expected 'no @tills matcher in the config' `
    -Actual $(if ($servesNobody) { 'no matcher' } else { 'still admits addresses' }) -Pass ($off.Status -eq 200 -and $servesNobody)

$on = Invoke-Api -Method 'POST' -Path '/api/v1/tills/lan-access' -Body @{ enabled = $true }
$back = (Get-ConfigText) -match '@tills\s+remote_ip'
Write-Check -Id 'TG.15' -Name 'lan-access-on-restores' -Expected 'the allowlist is back' `
    -Actual $(if ($back) { 'allowlist present' } else { 'still serving nobody (status ' + $on.Status + ')' }) -Pass ($on.Status -eq 200 -and $back)

# restart: the config is regenerated from the registry, so a divergence heals
Write-Output ''
Write-Output 'Restart the API service / PharmaOS app now, then press Enter to check that it came back and agrees with the registry.'
Read-Host -Prompt 'Press Enter when the app is running again' | Out-Null
$ready = Invoke-Api -Method 'GET' -Path '/api/v1/health/ready'
$registry = Invoke-Api -Method 'GET' -Path '/api/v1/tills'
$addresses = @()
if ($registry.Body -and $registry.Body.data.items) {
    $addresses = @($registry.Body.data.items | Where-Object { $_.is_active } | ForEach-Object { $_.client_address })
}
$configNow = Get-ConfigText
$agree = $true
foreach ($address in $addresses) {
    if (-not ($configNow -match [regex]::Escape($address))) { $agree = $false }
}
$servingNobodyNow = -not ($configNow -match '@tills\s+remote_ip')
$ok = ($ready.Status -eq 200) -and ($agree -or $servingNobodyNow)
Write-Check -Id 'TG.16' -Name 'restart-agrees-with-the-registry' -Expected 'ready 200 and every active till admitted' `
    -Actual ('ready ' + $ready.Status + ', registry ' + ($addresses -join ',') + ', ' + $(if ($agree) { 'all admitted' } else { 'divergence' })) -Pass $ok

Write-Raw -Id 'TG.17' -Name 'revoked-device-probe' -Text 'from the revoked device: https://<server-lan-ip>:9443/ must answer 404, and the till that is still active must still open the app'
Write-Raw -Id 'TG.18' -Name 'commit-failure' -Text 'revoke UPDATE on tills for the API role (ALTER TABLE tills OWNER TO ...; or REVOKE UPDATE ON tills FROM <role>), then revoke a till: expect 503 and the Caddyfile back to the previous allowlist; grant it again afterwards'
Write-Raw -Id 'TG.19' -Name 'helper-account' -Text 'confirm the helper runs as the app account without elevation: the log logs\till-gateway-reload.log must show a reload after an add/revoke, and no UAC prompt may appear'

Write-TgSummary
