# Assert-NoNativeCapture.ps1 — the capture class, held shut by a machine instead of a comment.
#
# WHY THIS FILE EXISTS, AND WHY IT IS WRITTEN AGAINST THE SYNTAX TREE. Four hosted runs of the backup
# drill failed, and every one of them was the same defect wearing a different face: PowerShell gives a
# native command a PIPE for its output, and any child that outlives the command inherits the write end,
# so the pipeline never closes and the step sits in silence until its timeout kills it.
#
#   52701657885  stderr merged into a captured pipeline (`$out = & $exe ... 2>&1` under 'Stop')
#   52706507726  `& $pgCtl start | Out-Null`
#   52713423190  `device-init` inside a helper function
#   52720413766  `& $pgCtl start` inside a helper function - NO pipe, NO 2>&1, NO capture, and it
#                still hung, because a call inside a FUNCTION is given a pipe even when nothing
#                captures it. The same line at script scope, in 52701657885, completed in seconds.
#
# The fourth one is why this gate reads the AST rather than the text. A line-based scan can see `|`
# and `2>&1`; it cannot see that a command sits inside a function body, and that is the shape that
# cost the last fifteen minutes. So the checks are on the parsed command, its redirections, and its
# ancestors:
#
#   A  a redirection that MERGES streams (`2>&1`, `*>&1`) - a file redirect (`> file`, `2>$null`) is
#      fine and is how the sanctioned forms work;
#   B  the command's value is captured - an assignment anywhere above it (`$x = & $exe ...`);
#   C  the command is piped onward into another command (`& $exe | Out-Null`, `exe | Select -First`);
#   D  the command sits inside a function body, where PowerShell gives it a pipe even uncaptured;
#   E  `Start-Process ... -Wait`, which on Windows waits for the process TREE - pg_ctl exiting does not
#      return the call while the postmaster it started is alive. -PassThru plus WaitForExit(n) waits
#      for the one process, and the timeout turns a surprise into a failure with a reason.
#
# WHAT IT DELIBERATELY ALLOWS. Some native commands return and leave nothing running, so there is no
# child to hold a handle. Those are listed by INVOCATION SHAPE below and nothing else: git, python,
# node, tar, icacls, certutil, netsh, where, sc, pg_isready, `--version` probes, `caddy
# validate|adapt|version`, `backup export-key`, and `powershell ... -File` (a script that runs to
# completion). The list is CLOSED: a command that is not on it fails the gate even if it looks
# harmless, and adding one is an edit to this file that a reviewer sees. That direction is chosen on
# purpose - a denylist of the servers we know about would have let `device-init` through, and
# `device-init` is what hung 52713423190.
#
# Read-only: it parses text. Nothing here runs a command or touches the machine.
#
#   powershell -ExecutionPolicy Bypass -File installer\verify\Assert-NoNativeCapture.ps1 -SelfTest
#   powershell -ExecutionPolicy Bypass -File installer\verify\Assert-NoNativeCapture.ps1
param(
    [string]$Root,
    [switch]$SelfTest
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

# Commands whose invocation is safe to capture or pipe because they return and leave no process behind.
$AllowedShapes = @(
    '--version',
    '\s-V\b',
    '\bgit\b',
    '\$python\w*',
    '\bpython3?\b',
    '\bnode\b',
    '\$node\w*',
    '\$tar\b',
    '\bicacls\b',
    '\bcertutil\b',
    '\bnetsh\b',
    '\bwhere\.exe\b',
    '\bsc\.exe\b',
    '\bpg_isready\b',
    '\$pgisready\w*',
    'caddy\w*\s+(validate|adapt|version)',
    'export-key',
    'powershell[\s\S]*?-File\b'   # a script that runs to completion; a server start would not match
)

# Bare names that are native commands when they appear as the first element of a command.
$NativeNames = @(
    'git', 'python', 'python3', 'node', 'npm', 'tar', 'icacls', 'certutil', 'netsh', 'where', 'sc',
    'caddy', 'pg_ctl', 'postgres', 'pg_dump', 'pg_restore', 'psql', 'createdb', 'initdb', 'pg_isready',
    'robocopy', 'powershell', 'pwsh', 'msiexec', 'device-init', 'pharmaos-api', 'reg', 'schtasks'
)

function Test-NativeCommand {
    param($Command)
    if ($Command.InvocationOperator -ne 'Unknown') { return $true }   # & or .
    $elements = $Command.CommandElements
    if ($elements.Count -eq 0) { return $false }
    $first = $elements[0]
    if ($first -is [System.Management.Automation.Language.VariableExpressionAst]) { return $true }
    $text = $first.Extent.Text.Trim('"', "'")
    if ($text -match '\.exe$') { return $true }
    foreach ($name in $NativeNames) {
        if ($text -ieq $name) { return $true }
    }
    return $false
}

function Get-ViolationRule {
    # Returns 'A', 'B', 'C', 'D' or $null for one parsed native command.
    param($Command)
    foreach ($redirection in $Command.Redirections) {
        if ($redirection.Extent.Text -match '\*\s*>&\s*1|2\s*>&\s*1') { return 'A' }
    }
    $node = $Command.Parent
    $inFunction = $false
    while ($null -ne $node) {
        if ($node -is [System.Management.Automation.Language.AssignmentStatementAst]) { return 'B' }
        if ($node -is [System.Management.Automation.Language.FunctionDefinitionAst]) { $inFunction = $true }
        $node = $node.Parent
    }
    if ($Command.Parent -is [System.Management.Automation.Language.PipelineAst]) {
        $elements = @($Command.Parent.PipelineElements)
        $index = -1
        for ($i = 0; $i -lt $elements.Count; $i++) { if ($elements[$i] -eq $Command) { $index = $i } }
        if ($index -ge 0 -and $index -lt ($elements.Count - 1)) { return 'C' }
    }
    if ($inFunction) { return 'D' }
    return $null
}

function Get-FileViolations {
    param([string]$Path)
    $tokens = $null
    $errors = $null
    $ast = [System.Management.Automation.Language.Parser]::ParseFile($Path, [ref]$tokens, [ref]$errors)
    if ($errors.Count -gt 0) {
        return @([pscustomobject]@{ Line = $errors[0].Extent.StartLineNumber; Rule = 'PARSE'; Text = $errors[0].Message })
    }
    $found = @()
    $commands = $ast.FindAll({ param($node) $node -is [System.Management.Automation.Language.CommandAst] }, $true)
    foreach ($command in $commands) {
        if ($command.CommandElements.Count -eq 0) { continue }
        if ($command.CommandElements[0].Extent.Text -ne 'Start-Process') { continue }
        foreach ($element in $command.CommandElements) {
            if ($element.Extent.Text -eq '-Wait') {
                $found += [pscustomobject]@{ Line = $command.Extent.StartLineNumber; Rule = 'E'; Text = $command.Extent.Text.Split("`n")[0].Trim() }
            }
        }
    }
    foreach ($command in $commands) {
        if (-not (Test-NativeCommand -Command $command)) { continue }
        $rule = Get-ViolationRule -Command $command
        if ($null -eq $rule) { continue }
        if ($command.Extent.Text -match ($AllowedShapes -join '|')) { continue }
        $text = $command.Extent.Text.Split("`n")[0]
        $found += [pscustomobject]@{ Line = $command.Extent.StartLineNumber; Rule = $rule; Text = $text.Trim() }
    }
    return $found
}

function Write-Violation {
    param([string]$Label, $Violation)
    $ruleText = switch ($Violation.Rule) {
        'A' { 'stderr merged into the command''s output (2>&1) - a surviving child can hold it open' }
        'B' { 'the command''s output is captured into a variable' }
        'C' { 'the command is piped into another command' }
        'D' { 'the command runs inside a function body, where PowerShell gives it a pipe even uncaptured' }
        'E' { 'Start-Process -Wait waits for the process tree on Windows; a surviving child keeps it waiting' }
        'PARSE' { 'the file does not parse' }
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
        Write-Host ('SELFTEST FAIL  {0}: expected no violation, found {1} (rule {2})' -f $Label, $violations.Count, $violations[0].Rule)
        return
    }
    if ($violations.Count -eq 1 -and $violations[0].Rule -eq $ExpectRule) {
        Write-Host ('SELFTEST PASS  {0}: rule {1} caught at line {2}' -f $Label, $ExpectRule, $violations[0].Line)
        return
    }
    $script:Failures++
    $got = if ($violations.Count -eq 0) { 'nothing' } else { ($violations | ForEach-Object { $_.Rule }) -join ',' }
    Write-Host ('SELFTEST FAIL  {0}: expected rule {1}, got {2}' -f $Label, $ExpectRule, $got)
}

if ($SelfTest) {
    $scratch = Join-Path ([System.IO.Path]::GetTempPath()) ('no-native-capture-' + [guid]::NewGuid().ToString('N'))
    $null = New-Item -ItemType Directory -Force -Path $scratch
    try {
        $bad = @(
            @{ Name = 'stderr merged';       Rule = 'A'; Body = '$out = & $ApiExe migrate 2>&1' },
            @{ Name = 'captured call';       Rule = 'B'; Body = '$code = & $ApiExe device-init' },
            @{ Name = 'captured paren';      Rule = 'B'; Body = '$version = (& $PgBin\postgres.exe -D $PgData) -join " "' },
            @{ Name = 'piped onward';        Rule = 'C'; Body = "& `$pgCtl @('-D', `$PgData, 'start') | Out-Null" },
            @{ Name = 'piped exe onward';    Rule = 'B'; Body = '$rows = postgres.exe -D $PgData | Select-Object -First 1' },
            @{ Name = 'inside a function';   Rule = 'D'; Body = "function Start-Cluster { & `$pgCtl -D `$PgData start -l `$PgLog }" },
            @{ Name = 'start-process wait';  Rule = 'E'; Body = "Start-Process -FilePath `$pgCtl -ArgumentList @('-D', `$PgData, 'start') -Wait" }
        )
        foreach ($case in $bad) {
            $file = Join-Path $scratch ('case-' + [guid]::NewGuid().ToString('N') + '.ps1')
            Set-Content -LiteralPath $file -Value $case.Body -Encoding UTF8
            Assert-Clean -Label $case.Name -Path $file -ExpectRule $case.Rule
        }
        $good = @(
            @{ Name = 'allowlisted probe';   Body = '$v = & git rev-parse HEAD' },
            @{ Name = 'cmdlet pipeline';     Body = "Get-ChildItem -Recurse | Where-Object { `$_.Name -like '*.ps1' }" },
            @{ Name = 'commented out';       Body = '# $out = & $exe migrate 2>&1' },
            @{ Name = 'script scope uncaptured'; Body = "& `$pgCtl -D `$PgData start -l `$PgLog" },
            @{ Name = 'start-process form';  Body = "Start-Process -FilePath `$ApiExe -ArgumentList @('migrate') -NoNewWindow -PassThru -RedirectStandardOutput `$o -RedirectStandardError `$e" },
            @{ Name = 'file redirect';       Body = '& $ApiExe migrate --preflight-only > $preflightJson' }
        )
        foreach ($case in $good) {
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
    Write-Host 'SELFTEST PASS  all 13 cases matched: the gate catches the merge, the capture, the pipe, the function body and the tree-wait, and stays quiet on the allowed forms'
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
    foreach ($violation in @(Get-FileViolations -Path $file.FullName)) {
        $total++
        $label = $file.FullName.Substring($Root.Length).TrimStart('\', '/')
        Write-Violation -Label $label -Violation $violation
    }
}

if ($total -ne 0) {
    Write-Host ('FAIL  NO-NATIVE-CAPTURE  files={0} violations={1}' -f $files.Count, $total)
    Write-Host '  PowerShell gives a native command a pipe for its output, and a child that outlives the'
    Write-Host '  command (a postmaster, an API server) keeps the write end, so the call never returns and'
    Write-Host '  the step hangs until its timeout. That is how 52701657885, 52706507726, 52713423190 and'
    Write-Host '  52720413766 were lost, none of them about the work they were running.'
    Write-Host '  Fix: Start-Process with -RedirectStandardOutput/-RedirectStandardError to files and'
    Write-Host '  -Wait -PassThru for the exit code - the form Test-BackupRestore.ps1 uses. Read'
    Write-Host '  installer/README.md, the section on native commands, before changing the line.'
    exit 1
}

Write-Host ('PASS  NO-NATIVE-CAPTURE  files={0} violations=0  rule=no merge, no capture, no pipe, no native call inside a function under installer\' -f $files.Count)
exit 0
