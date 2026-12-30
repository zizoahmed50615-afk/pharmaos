# Assert-TgDecidedFloor.ps1 — the floor under "exit 2 means nothing failed".
#
# WHY THIS FILE EXISTS. Verify-TillGateway.ps1 exits 2 when nothing failed and some facts were left
# undecided, and the workflow reads 2 as "no defect" and passes the job. That reading is right - the
# undecided facts are named and printed - but on its own it has no floor: a run whose every check
# came back RAW also exits 2, and the job would pass having decided nothing. The only things standing
# between that and a green job were the printed "TG DECIDED:" line and a warning annotation, which
# are prose, not a gate.
#
# So the count the script prints about itself is now read back and held to a number.
#
# THE NUMBER IS MEASURED, NOT ASPIRED TO. Run 52661168124 (sha 96eee81, 30 December 2026) printed
# "TG DECIDED: 7 of 12 checks decided, 5 undecided (RAW): TG.5b, TG.6, TG.9, TG.10, TG.11" and job
# conclusion success. Those five cannot be decided on a hosted runner and never will be: TG.5b needs
# the LAN switch opened by the API half, TG.6 needs the Caddyfile that same half generates, TG.9 and
# TG.11 need a person at the keyboard, and TG.10 needs a second machine on the LAN. 7 of 12 is
# therefore the ceiling here as well as the measurement - so a floor of 7 fails the job the moment a
# check that used to be decided turns RAW, which is the regression this gate is for. It is not 12:
# a floor above the ceiling is a permanently red job, which is the defect TG.5 already taught us.
#
# Read-only: it reads one line of text. Nothing here touches the machine. Every line it prints goes
# to the host stream (Write-Host) so that the only value the function returns is the exit code - a
# returned array here would be coerced by `exit`, which is how a floor silently becomes 0.
param(
    [string]$DecidedLine,
    [int]$Floor = 7,
    [switch]$SelfTest
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Test-Floor {
    param([string]$Line, [int]$Minimum)
    if ([string]::IsNullOrWhiteSpace($Line)) {
        Write-Host 'FAIL  TG-DECIDED-FLOOR  decided-count  expected=a "TG DECIDED: X of Y" line actual=none'
        Write-Host '  The gate printed no decided-count line, so this run cannot say what it decided.'
        Write-Host '  A run that cannot say what it decided is not a pass, whatever its exit code was.'
        return 1
    }
    $m = [regex]::Match($Line, 'TG DECIDED:\s+(\d+)\s+of\s+(\d+)\s+checks decided')
    if (-not $m.Success) {
        Write-Host ('FAIL  TG-DECIDED-FLOOR  decided-count  expected="TG DECIDED: X of Y checks decided" actual=' + $Line)
        Write-Host '  The line is there but unreadable, so the count cannot be held to the floor.'
        return 1
    }
    $decided = [int]$m.Groups[1].Value
    $total = [int]$m.Groups[2].Value
    if ($decided -lt $Minimum) {
        Write-Host ('FAIL  TG-DECIDED-FLOOR  decided-count  expected=at least {0} of {1} decided actual={2} of {3}' -f $Minimum, $total, $decided, $total)
        Write-Host ('  ' + $Line)
        Write-Host '  Exit 2 means "nothing failed" only while the gate still decides something. Below the'
        Write-Host ('  floor of {0}, a green job would be asserting facts this machine never checked.' -f $Minimum)
        return 1
    }
    Write-Host ('PASS  TG-DECIDED-FLOOR  decided-count  expected=at least {0} of {1} decided actual={2} of {3}' -f $Minimum, $total, $decided, $total)
    return 0
}

if ($SelfTest) {
    # Every way this can go wrong is planted, including the two that look like a pass.
    $cases = @(
        @{ Name = 'the measured run'; Line = 'TG DECIDED: 7 of 12 checks decided, 5 undecided (RAW): TG.5b, TG.6, TG.9, TG.10, TG.11'; Expect = 0 },
        @{ Name = 'a full sweep'; Line = 'TG DECIDED: 12 of 12 checks decided, 0 undecided (RAW): none'; Expect = 0 },
        @{ Name = 'one decided check fewer than measured'; Line = 'TG DECIDED: 6 of 12 checks decided, 6 undecided (RAW): TG.5b, TG.6, TG.7a, TG.9, TG.10, TG.11'; Expect = 1 },
        @{ Name = 'nothing decided at all'; Line = 'TG DECIDED: 0 of 12 checks decided, 12 undecided (RAW): TG.1'; Expect = 1 },
        @{ Name = 'the summary never reached'; Line = 'TG DECIDED: line missing - the gate did not reach its summary'; Expect = 1 },
        @{ Name = 'no line at all'; Line = ''; Expect = 1 }
    )
    $bad = 0
    foreach ($case in $cases) {
        $got = Test-Floor -Line $case.Line -Minimum $Floor
        if ($got -eq $case.Expect) {
            Write-Host ('SELFTEST PASS  {0}: exit {1} as required' -f $case.Name, $got)
        }
        else {
            Write-Host ('SELFTEST FAIL  {0}: exit {1}, required {2}' -f $case.Name, $got, $case.Expect)
            $bad += 1
        }
    }
    if ($bad -gt 0) {
        Write-Host ('SELFTEST FAIL  {0} of {1} cases did not match' -f $bad, $cases.Count)
        exit 1
    }
    Write-Host ('SELFTEST PASS  all {0} cases matched' -f $cases.Count)
    exit 0
}

$verdict = Test-Floor -Line $DecidedLine -Minimum $Floor
exit $verdict
