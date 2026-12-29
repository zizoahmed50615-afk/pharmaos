# Invoke-Native, exercised on the two things it exists to prevent: a child that
# outlives its parent, and a call that never returns. Output is deliberately not
# asserted here - the helper writes to the console rather than capturing, so what it
# prints belongs to the job log, not to this test.
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'ps-native.ps1')

$failures = 0
function Check {
    param([string]$What, $Got, $Want)
    if ("$Got" -eq "$Want") { Write-Host "  ok   $What" -ForegroundColor Green }
    else { Write-Host "  FAIL $What - got '$Got', wanted '$Want'" -ForegroundColor Red; $script:failures++ }
}

$sh = if ($IsWindows) { $env:ComSpec } else { '/bin/sh' }
$echoArgs = if ($IsWindows) { @('/c', 'echo hello-from-native') } else { @('-c', 'echo hello-from-native') }

$r = Invoke-Native -FilePath $sh -Arguments $echoArgs -Label 'echo'
Check 'exit code is passed through' $r.Code 0
Check 'and it is not reported as a timeout' $r.TimedOut $false

$exitArgs = if ($IsWindows) { @('/c', 'exit 3') } else { @('-c', 'exit 3') }
$r = Invoke-Native -FilePath $sh -Arguments $exitArgs -Label 'exit 3'
Check 'a non-zero exit is reported, not thrown' $r.Code 3

# The hang this helper exists for: a child that outlives its parent holding the output.
$spawnArgs = if ($IsWindows) { @('/c', 'start /b ping -n 20 127.0.0.1 >nul & echo parent-done') } else { @('-c', 'sleep 30 & echo parent-done') }
$sw = [System.Diagnostics.Stopwatch]::StartNew()
$r = Invoke-Native -FilePath $sh -Arguments $spawnArgs -Label 'child outlives parent' -TimeoutSeconds 20
$sw.Stop()
Check 'a lingering grandchild does not hang the call' ($sw.Elapsed.TotalSeconds -lt 10) $true
Check 'and it is not reported as a timeout' $r.TimedOut $false

# A call that never returns is killed and says so.
$sleepArgs = if ($IsWindows) { @('/c', 'ping -n 30 127.0.0.1 >nul') } else { @('-c', 'sleep 30') }
$sw = [System.Diagnostics.Stopwatch]::StartNew()
$r = Invoke-Native -FilePath $sh -Arguments $sleepArgs -Label 'slow' -TimeoutSeconds 1
$sw.Stop()
Check 'a timeout is reported as a timeout' $r.TimedOut $true
Check 'and it comes back near the deadline' ($sw.Elapsed.TotalSeconds -lt 15) $true

if ($failures -gt 0) { Write-Host "`nps-native: $failures check(s) failed" -ForegroundColor Red; exit 1 }
Write-Host "`nps-native: every check passed" -ForegroundColor Green
