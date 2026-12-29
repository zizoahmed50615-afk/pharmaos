# Run an executable, never hang on it, and never hang on what it spawns.
#
# Two defects this exists to prevent, both met on the self-hosted runner tonight:
#
#  1. A child that outlives its parent holding the output. When a native command's
#     output is captured in PowerShell (`& $exe ... 2>&1`, `... | Out-Null`), the
#     command gets a pipe and the pipeline waits for end-of-file on it. A grandchild
#     inherits that pipe: initdb spawns `postgres --single`, and pg_ctl detaches a
#     whole postmaster that never closes it. suite-windows run 49393185323 sat inside
#     initdb for 58 minutes until the job cap killed it, and said nothing.
#  2. A native call with no timeout is a job that hangs until something outside kills
#     it. A killed job says far less than one that timed out and said so.
#
# So there is no redirection and no pipe at all: the command writes straight to the
# console, which in a workflow is the job log - where a human looks anyway - and the
# wait is on the process itself, bounded. Nothing is captured, so nothing can be
# swallowed, and no handle exists for a detached child to hold open.
function Invoke-Native {
    param(
        [Parameter(Mandatory)][string]$FilePath,
        [string[]]$Arguments = @(),
        [int]$TimeoutSeconds = 300,
        [string]$Label = 'the command',
        # A process inherits the OS working directory, not PowerShell's location -
        # Push-Location does not move it, which is how the first version looked for
        # scripts/generate_sbom.py at the repository root. Set it explicitly.
        [string]$WorkingDirectory = ''
    )
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $FilePath
    $psi.Arguments = (($Arguments | ForEach-Object {
                if ($_ -match '\s') { '"' + ($_ -replace '"', '\"') + '"' } else { $_ }
            }) -join ' ')
    $psi.UseShellExecute = $false
    if ($WorkingDirectory) { $psi.WorkingDirectory = $WorkingDirectory }
    $proc = [System.Diagnostics.Process]::Start($psi)
    $exited = $proc.WaitForExit($TimeoutSeconds * 1000)
    if (-not $exited) {
        try { $proc.Kill($true) } catch { try { $proc.Kill() } catch { } }
        Write-Host "  TIMED OUT: $Label ran for $TimeoutSeconds seconds and was killed" -ForegroundColor Red
    }
    return [pscustomobject]@{ Code = if ($exited) { $proc.ExitCode } else { -1 }; TimedOut = (-not $exited) }
}
