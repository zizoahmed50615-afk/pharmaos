# Assert-NoNativeCapture.ps1 — the pipe class, held shut by a machine instead of a comment.
#
# WHY THIS FILE EXISTS. Three hosted runs of the backup drill failed, each in a shape that looked new
# and each the same defect: a PowerShell line that CAPTURES a native command's output - `$out = & $exe
# 2>&1`, or `& $exe | Out-Null` - keeps a read handle open in the parent, and any child that outlives
# the command inherits the write end of it, so the pipeline never closes and the step sits in silence
# until its timeout kills it. Run 52701657885 lost the reason the backup failed (stderr under 'Stop'),
# 52706507726 hung on `pg_ctl start`, and 52713423190 hung on `device-init`. Three fixes, one class.
#
# The class was then eliminated from Test-BackupRestore.ps1 and written into installer/README.md. But a
# section in a README is a note to whoever reads it, and the person who next needs a command's output
# will reach for the obvious form - `$x = & $exe ...` - because it is the form that works everywhere
# except here. So the rule is a gate: this script reads the installer's scripts and fails on the
# capture, with the rule named and the place to read about it.
#
# WHAT IT CHECKS, on every non-comment line of every .ps1 under installer\:
#   A  `2>&1` anywhere in code - merges stderr into the pipeline that can be held open.
#   B  an assignment from the call operator: `$x = & $exe ...` / `$x = (& $exe ...)`.
#   C  a pipeline whose left side invokes a native command: `& $exe | ...`, `foo.exe | ...`,
#      `pg_ctl ... | ...`.
#
# WHAT IT DELIBERATELY ALLOWS, and why that is not a hole. Some captures are harmless: the command
# returns and leaves nothing running, so there is no child to hold the handle. Those are listed by
# INVOCATION SHAPE below (git, python, node, icacls, certutil, netsh, where, sc, `--version` probes,
# `caddy validate`/`caddy adapt`, `backup export-key`) and nothing else. The list is closed: a command
# that is not on it fails the gate even if it looks harmless, and adding one is an edit to this file
# that a reviewer sees. That direction is chosen on purpose - a denylist of the servers we know about
# would have let `device-init` through, which is exactly what happened.
#
# Read-only: it reads text. Nothing here runs a command or touches the machine.
#
#   powershell -ExecutionPolicy Bypass -File installer\verify\Assert-NoNativeCapture.ps1 -SelfTest
#   powershell -ExecutionPolicy Bypass -File installer\verify\Assert-NoNativeCapture.ps1
param(
    [string]$Root,
    [switch]$SelfTest
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

# Commands whose capture is safe because they return and leave no process behind. Matched against the
# code of the line, case-insensitively. Everything not matched here is a violation.
$AllowedShapes = @(
    '--version',            # a version probe: prints and exits
    '\s-V\b',
    '\bgit\b',
    '\$python\w*',         # $Python / $PythonExe - the build scripts' interpreter
    '\bpython3?\b',
    '\bnode\b',
    '\$node\w*',
    '\bicacls\b',           # terminates; used for ACL reads and grants
    '\bcertutil\b',
    '\bnetsh\b',
    '\bwhere\.exe\b',
    '\bsc\.exe\b',
    'caddy\w*\s+(validate|adapt|version)',   # a parse or a version probe, not the server
    'export-key'            # pharmaos-api backup export-key: prints one key and exits
)

# Tokens that mean "this segment starts a native command". Used only for rule C (the pipe's left side).
$NativeNames = @(
    'git', 'python', 'python3', 'node', 'npm', 'icacls', 'certutil', 'netsh', 'where', 'sc',
    'caddy', 'pg_ctl', 'postgres', 'pg_dump', 'pg_restore', 'psql', 'createdb', 'initdb',
    'robocopy', 'powershell', 'pwsh', 'msiexec', 'device-init', 'pharmaos-api', 'reg', 'schtasks'
)

function Get-CodePortion {
    # Everything outside quotes, with a trailing # comment removed. Quoted text is not code: the
    # sanctioned Start-Process redirect is a STRING that contains `2>&1`, and flagging it would teach
    # people to ignore this gate.
    param([string]$Line)
    $sb = New-Object System.Text.StringBuilder
    $inSingle = $false
    $inDouble = $false
    for ($i = 0; $i -lt $Line.Length; $i++) {
        $ch = $Line[$i]
        if ($ch -eq '`' -and $inDouble -and $i + 1 -lt $Line.Length) { $i++; continue }
        if ($ch -eq "'" -and -not $inDouble) { $inSingle = -not $inSingle; continue }
        if ($ch -eq '"' -and -not $inSingle) { $inDouble = -not $inDouble; continue }
        if ($ch -eq '#' -and -not $inSingle -and -not $inDouble) {
            if ($i -eq 0 -or [char]::IsWhiteSpace($Line[$i - 1])) { break }
        }
        if (-not $inSingle -and -not $inDouble) { [void]$sb.Append($ch) }
    }
    return $sb.ToString()
}

function Test-AllowedShape {
    param([string]$Code)
    foreach ($pattern in $AllowedShapes) {
        if ($Code -imatch $pattern) { return $true }
    }
    return $false
}

function Get-NativeViolation {
    # Returns 'A', 'B', 'C' or $null for one line of code.
    param([string]$Code)
    if ([string]::IsNullOrWhiteSpace($Code)) { return $null }
    if ($Code -match '2>&1') { return 'A' }
    if ($Code -match '=\s*\(?\s*&\s') { return 'B' }
    if ($Code.Contains('|')) {
        # Only the segment's FIRST token is judged. A substring match would flag
        # `Get-Process pharmaos-api | Stop-Process`, which is a cmdlet pipeline over a name that
        # happens to look native - and a gate that flags those gets switched off within a week.
        $left = $Code.Substring(0, $Code.IndexOf('|')).Trim()
        # `$rows = postgres.exe ... | Select-Object` is the same violation one assignment away:
        # the pipeline's first command is native even though the line starts with a variable.
        $left = [regex]::Replace($left, '^[\w.$\[\]'']+\s*=\s*', '')
        $left = $left.TrimStart('(', '@', '$').Trim()
        $isNative = $false
        if ($left.StartsWith('&')) { $isNative = $true }
        else {
            $first = ($left -split '\s+')[0].Trim('(', '"', "'", '\')
            if ($first -match '\.exe$') { $isNative = $true }
            else {
                foreach ($name in $NativeNames) {
                    if ($first -ieq $name) { $isNative = $true; break }
                }
            }
        }
        if ($isNative) { return 'C' }
    }
    return $null
}

function Get-FileViolations {
    param([string]$Path)
    $result = @()
    $number = 0
    foreach ($line in [System.IO.File]::ReadAllLines($Path)) {
        $number++
        $code = Get-CodePortion -Line $line
        $rule = Get-NativeViolation -Code $code
        if ($null -ne $rule) {
            if (Test-AllowedShape -Code $code) { continue }
            $result += [pscustomobject]@{ Line = $number; Rule = $rule; Text = $line.Trim() }
        }
    }
    return $result
}

function Write-Violation {
    param([string]$Label, $Violation)
    $ruleText = switch ($Violation.Rule) {
        'A' { 'stderr merged into a pipeline that a surviving child can hold open (2>&1)' }
        'B' { 'the call operator''s output is captured into a variable' }
        'C' { 'a native command is piped into another command' }
    }
    Write-Host ('FAIL  NO-NATIVE-CAPTURE  {0}:{1}  rule={2}  {3}' -f $Label, $Violation.Line, $Violation.Rule, $ruleText)
    Write-Host ('  ' + $Violation.Text)
}

$script:Failures = 0

function Assert-Clean {
    param([string]$Label, [string]$Path, [string]$ExpectRule)
    $violations = @(Get-FileViolations -Path $Path)
    if ($ExpectRule -eq '0') {
        if ($violations.Count -eq 0) {
            Write-Host ('SELFTEST PASS  {0}: no violation, as expected' -f $Label)
            return
        }
        $script:Failures++
        Write-Host ('SELFTEST FAIL  {0}: expected no violation, found {1}' -f $Label, $violations.Count)
        return
    }
    if ($violations.Count -eq 1 -and $violations[0].Rule -eq $ExpectRule) {
        Write-Host ('SELFTEST PASS  {0}: rule {1} caught at line {2}' -f $Label, $ExpectRule, $violations[0].Line)
        return
    }
    $script:Failures++
    $found = if ($violations.Count -eq 0) { 'nothing' } else { ($violations | ForEach-Object { $_.Rule }) -join ',' }
    Write-Host ('SELFTEST FAIL  {0}: expected rule {1}, got {2}' -f $Label, $ExpectRule, $found)
}

if ($SelfTest) {
    # The four planted shapes are the ones that cost fifteen minutes each, plus the shapes a person
    # will actually write that must NOT be flagged - because a gate that cries wolf is turned off.
    $scratch = Join-Path ([System.IO.Path]::GetTempPath()) ('no-native-capture-' + [guid]::NewGuid().ToString('N'))
    $null = New-Item -ItemType Directory -Force -Path $scratch
    try {
        $cases = @(
            @{ Name = 'stderr merge';        Rule = 'A'; Body = '$out = & $ApiExe migrate 2>&1' },
            @{ Name = 'captured call';       Rule = 'B'; Body = '$code = & $ApiExe device-init' },
            @{ Name = 'captured paren call'; Rule = 'B'; Body = '$version = (& $PgBin\postgres.exe -D $PgData) -join " "' },
            @{ Name = 'piped native';        Rule = 'C'; Body = "& `$pgCtl @('-D', `$PgData, 'start') | Out-Null" },
            @{ Name = 'piped exe';           Rule = 'C'; Body = '$rows = postgres.exe -D $PgData | Select-Object -First 1' },
            @{ Name = 'piped bare native';   Rule = 'C'; Body = 'icacls C:\x /reset | Out-Null' }
        )
        # 'piped bare native' is deliberately a shape the ALLOWED list also names, to prove the allowed
        # list is consulted only after a violation is found - icacls is allowed, so this case expects 0.
        $cases[5].Rule = '0'
        foreach ($case in $cases) {
            $file = Join-Path $scratch ('case-' + [guid]::NewGuid().ToString('N') + '.ps1')
            Set-Content -LiteralPath $file -Value $case.Body -Encoding UTF8
            Assert-Clean -Label $case.Name -Path $file -ExpectRule $case.Rule
        }

        $clean = @(
            @{ Name = 'version probe';   Body = '$v = & git rev-parse HEAD' },
            @{ Name = 'cmdlet pipeline'; Body = "Get-ChildItem -Recurse | Where-Object { `$_.Name -like '*.ps1' }" },
            @{ Name = 'commented out';   Body = '# $out = & $exe migrate 2>&1' },
            @{ Name = 'string argument'; Body = '$cmd = "`"$ApiExe`" >> `"$ApiLog`" 2>&1"' },
            @{ Name = 'sanctioned form'; Body = "& `$pgCtl -D `$PgData start -l `$PgLog" }
        )
        foreach ($case in $clean) {
            $file = Join-Path $scratch ('case-' + [guid]::NewGuid().ToString('N') + '.ps1')
            Set-Content -LiteralPath $file -Value $case.Body -Encoding UTF8
            Assert-Clean -Label $case.Name -Path $file -ExpectRule '0'
        }
    }
    finally {
        Remove-Item -LiteralPath $scratch -Recurse -Force -ErrorAction SilentlyContinue
    }

    if ($script:Failures -ne 0) {
        Write-Host ('SELFTEST FAIL  {0} case(s) did not land where expected; the gate itself cannot be trusted' -f $script:Failures)
        exit 1
    }
    Write-Host ('SELFTEST PASS  all {0} cases matched: the gate catches the four capture shapes and stays quiet on the allowed ones' -f 11)
    exit 0
}

# Default: scan the installer's own scripts.
if (-not $Root) { $Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path }
$installer = Join-Path $Root 'installer'
if (-not (Test-Path -LiteralPath $installer)) {
    Write-Host ('FAIL  NO-NATIVE-CAPTURE  expected an installer folder at {0} actual=missing' -f $installer)
    exit 1
}

$files = @(Get-ChildItem -LiteralPath $installer -Filter '*.ps1' -Recurse -File)
$total = 0
foreach ($file in $files) {
    $violations = @(Get-FileViolations -Path $file.FullName)
    foreach ($violation in $violations) {
        $total++
        $label = $file.FullName.Substring($Root.Length).TrimStart('\', '/')
        Write-Violation -Label $label -Violation $violation
    }
}

if ($total -ne 0) {
    Write-Host ('FAIL  NO-NATIVE-CAPTURE  files={0} violations={1}' -f $files.Count, $total)
    Write-Host '  A captured native command keeps a handle open, and a child that outlives the command'
    Write-Host '  holds it, so the step hangs until its timeout with no output. That is how runs'
    Write-Host '  52701657885, 52706507726 and 52713423190 were lost, none of them about the work.'
    Write-Host '  Fix: let the command write straight to the log and read $LASTEXITCODE, or use'
    Write-Host '  Start-Process with -RedirectStandardOutput to a file. Read installer/README.md, the'
    Write-Host '  section on pipes and native commands, before changing the line.'
    exit 1
}

Write-Host ('PASS  NO-NATIVE-CAPTURE  files={0} violations=0  rule=no pipe, no 2>&1, no captured native output anywhere under installer\' -f $files.Count)
exit 0
