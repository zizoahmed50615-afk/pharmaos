param(
    [Parameter(Mandatory = $true)]
    [string]$ApiExe,
    [string]$LogDir,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$ApiArgs
)

# Scheduled tasks must not flash a console window. Keep the API executable as
# a console build for Electron diagnostics, but launch it through this hidden
# PowerShell host for unattended maintenance commands.
#
# The task's own output is captured, not discarded. Propagating only an exit
# code threw away the one artifact that explains a failure: the compliance drain
# prints a JSON report of what it submitted and what the authority answered, and
# Task Scheduler's history is not somewhere anyone looks. Writing it next to the
# app's own logs means the answer is already in the folder the recovery screen
# opens.
$ErrorActionPreference = 'Stop'
$commandName = if ($ApiArgs -and $ApiArgs.Count -gt 0) { $ApiArgs[0] } else { 'task' }
if ($LogDir) {
    try {
        New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
        $stamp = Get-Date -Format 'yyyyMMdd'
        $outFile = Join-Path $LogDir ("{0}-{1}.out.log" -f $commandName, $stamp)
        $errFile = Join-Path $LogDir ("{0}-{1}.err.log" -f $commandName, $stamp)
        $process = Start-Process -FilePath $ApiExe -ArgumentList $ApiArgs -WindowStyle Hidden -Wait -PassThru `
            -RedirectStandardOutput $outFile -RedirectStandardError $errFile
    } catch {
        # A logging failure must not stop the task from running.
        $process = Start-Process -FilePath $ApiExe -ArgumentList $ApiArgs -WindowStyle Hidden -Wait -PassThru
    }
} else {
    $process = Start-Process -FilePath $ApiExe -ArgumentList $ApiArgs -WindowStyle Hidden -Wait -PassThru
}
exit $process.ExitCode
