# Notes for whoever touches the installer pipeline next

Written on the night of 13-14 December 2026, after the Windows launch rehearsal
finally ran past its first step. Two things are worth more than the fixes
themselves, because both cost hours and both will happen again.

## A check that passes and a job that fails anyway

Twice in one night the assertion was right and the thing running it was wrong.
Both times the evidence looked green in the exact place I was reading.

**1. A transcript that claims a pass the step did not earn.** The rehearsal writes
a transcript, and the workflow prints it as evidence. On run 49156009012 the
transcript ended "=== every step passed ===" while the step itself had failed, so
the log carried both a failure and a claim of success, and the claim was the
easier thing to read. The collect step now fails when the transcript says every
step passed and the step outcome is not success. The summary is not evidence; the
step outcome is.

**2. A self-test that fails the job it is proving.** A new step starts the
rehearsal with the admin password deliberately absent and asserts that the guard
stops it. Run 49174327195 died there: the log says "guard fired in 1.7 s and named
PHARMAOS_REHEARSAL_ADMIN_PASSWORD" and the step was still marked failure. GitHub
appends `exit $LASTEXITCODE` to a pwsh step, and the run the step deliberately
starts is supposed to exit non-zero, so the step inherited that 1. The fix is one
line - reset `$global:LASTEXITCODE = 0` after the assertions - and the cost was
the whole rehearsal step, which was skipped.

The pattern: when a check exists to observe a failure, the thing that runs it must
not inherit that failure. Before adding a step that proves something is red, ask
what exit code the step itself will report.

## The other half: a step that can wait forever

Run 49165808121 sat in step 3 for 29 minutes and died at the workflow's step cap
with no failure line at all, because a native call with no timeout is a job that
hangs until something outside kills it. Every native call in
`installer/launch-rehearsal.ps1` now goes through `Invoke-NativeCapped`, which has
a timeout and returns the exit code instead of throwing; one 1500-second deadline
is checked between steps and clamps every long call; and the run starts with a
guard that names a missing variable in the first second. The self-test
(`-SelfTestTimeouts`) proves on Windows that a child that never returns is cut at
its cap.

A killed job tells you nothing. A timed-out call tells you which call.

## Reading a failure

- The job log carries the transcript, and the transcript names the section it
  stopped in. `=== rehearsal FAILED at 3. branch, users and roles (2/11 passed) ===`
  is the line to look for.
- `C:\ProgramData\PharmaOS\logs\` holds what the product itself wrote: `api.log`,
  `pg.log`, `install-status.txt`, and the stdout/stderr of every capped native
  call (`rehearsal-<operation>.stdout.log`).
- A device that already has PharmaOS installed is a valid input. The rehearsal
  asserts end state, not authorship, so "already provisioned" is a pass.

## The third one: a branch nothing executes

Run 49179536084 passed step 0 and every assertion of step 1, then died in step 2
on `The term 'kid=$($licence.kid)' is not recognized`. The cause was one line in
`installer/launch-rehearsal.ps1`: `Write-Host "  device HWID: $hwid'`, a string
that was never closed and carried a stray apostrophe. PowerShell allows a
double-quoted string to run across lines, so the fifteen lines after it became
part of that string, `$env:PHARMAOS_REHEARSAL_LICENSE` interpolated to nothing,
and what was left of the statement was a command named `kid=...`. The file
parsed. Every earlier run passed because no run had ever reached that line: it
sits in the branch that runs only when the licence secret is absent.

Two things came out of it, and both are now on every run:

- `-SelfTestLicenceBranches` executes both branches of step 2, cut out of this
  file between two markers rather than copied, with only the two product calls
  replaced. The absent-licence branch must print its UNPROVEN message and carry
  on; the licensed branch must print its NOTE with a real id and kind in it and
  pass the step. A branch a run only sometimes takes is a branch that is only
  sometimes executed, and this makes it always.
- The same self-test parses every script in `installer\` and fails on any quoted
  string that runs past the end of its line (here-strings exempt). That is the
  fault class, caught statically, in branches no run takes.

Before the fix, the self-test reports seven such strings and then fails to parse
step 2; after it, 812 strings across 11 scripts and both branches pass. If you
change step 2, keep the two markers - the self-test fails loudly when they are
gone rather than quietly proving nothing.

## The fourth one: an ACL grant that was only valid on directories

Run 49184129428 installed over an existing device and the rehearsal then died at
step 1: `postgres: could not access the server configuration file
C:/ProgramData/PharmaOS/pgdata/postgresql.conf: Permission denied`. The first
install on the same machine had worked, because initdb had not yet created those
files.

`install-steps.ps1` ran

    icacls $pgData /inheritance:r /grant SYSTEM:F Administrators:F \
           Users:(OI)(CI)M installer:(OI)(CI)M /T

`(OI)(CI)` is only valid on a directory. On every FILE icacls applied just the two
grants that carry no inheritance flags, SYSTEM and Administrators, while
`/inheritance:r` removed the entry the file had inherited from pgdata. The
configuration ended up as `D:PAI(A;;FA;;;SY)(A;;FA;;;BA)` with its owner's entry
gone - and postgres.exe drops the Administrators group from its own token, so the
server could not read its own configuration. A diagnostic run read the ACLs off
the device and that SDDL is where the answer was.

The install now grants the DIRECTORY with inheritance and rewrites nothing that
already exists, and then asks postgres itself, `postgres -D <pgdata> -C
data_directory`, which is the same read that failed. If that fails on a device
whose files were already stripped, it adds the entries back - adding only, never
removing - and asks again, failing the install if the answer is still no.

`installer/verify/Test-InstallAcls.ps1` reproduces it on a scratch tree in both
modes: `-Mode Legacy` must find the file unreadable for a token without
Administrators, `-Mode Fixed` must find it readable and unchanged when applied
twice. The workflow runs both before the install. If the legacy line ever stops
reproducing the defect, the check fails rather than passing quietly.

Two lessons worth keeping. A grant that names inheritance flags and a target that
cannot hold them is silently partial, and icacls says "Successfully processed" while
it is. And the instrument matters: this was invisible until the installer's own
icacls output stopped being thrown away with `Out-Null`.
