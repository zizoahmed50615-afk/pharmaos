# installer/verify/Test-InstallAcls.ps1 - does the install leave a cluster its own
# server can read?
#
# postgres.exe drops the Administrators group from its own token
# (pgwin32_set_restricted_token), so an access control entry for Administrators
# does not help it. What matters is an entry for a principal that token keeps:
# the user's own SID, BUILTIN\Users, Authenticated Users or Everyone.
#
# Run 49184129428 failed rehearsal step 1 with
#   postgres: could not access the server configuration file
#   "C:/ProgramData/PharmaOS/pgdata/postgresql.conf": Permission denied
# after the second install on the same machine. The file had been left with
#   D:PAI(A;;FA;;;SY)(A;;FA;;;BA)
# and its owner's own entry gone. The cause was the installer's line
#   icacls $pgData /inheritance:r /grant SYSTEM:F Administrators:F \
#          Users:(OI)(CI)M installer:(OI)(CI)M /T
# because (OI)(CI) is only valid on a directory: on every FILE icacls applied
# just the two grants that carry no inheritance flags, and /inheritance:r had
# already removed the entry the file inherited from pgdata.
#
# This script reproduces that on a scratch tree, on the platform that runs the
# installer, and asks the only question that matters. Two modes:
#   -Legacy  applies the line above and expects the file to become unreadable for
#            a token without Administrators. If it comes back readable, the test
#            is toothless and exits non-zero: a test that cannot fail is not one.
#   -Fixed   applies the replacement policy and expects the file to stay readable.
#
# Exit 0 means "this mode behaved as expected". Exit 1 means it did not.

param(
    [ValidateSet('Legacy', 'Fixed')]
    [string]$Mode = 'Fixed'
)

$ErrorActionPreference = 'Stop'

$sid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$userName = "$env:USERDOMAIN\$env:USERNAME"
$root = Join-Path ([System.IO.Path]::GetTempPath()) ("acl-verify-" + [guid]::NewGuid().ToString('N'))
$pgData = Join-Path $root 'pgdata'
$conf = Join-Path $pgData 'postgresql.conf'

function Remove-Scratch {
    if (Test-Path -LiteralPath $root) {
        # The ACL under test may deny this account; take it back before deleting.
        icacls $root /grant "*${sid}:(OI)(CI)F" /T 2>&1 | Out-Null
        Remove-Item -Recurse -Force -LiteralPath $root -ErrorAction SilentlyContinue
    }
}

function Test-CanReadWithoutAdministrators([string]$Path) {
    # The effective entries, inherited ones included. A token that has dropped
    # Administrators keeps its own SID, Users, Authenticated Users and Everyone.
    $acl = Get-Acl -LiteralPath $Path
    $keep = @($sid, 'S-1-5-32-545', 'S-1-5-11', 'S-1-1-0')
    $read = [System.Security.AccessControl.FileSystemRights]::Read
    foreach ($ace in $acl.Access) {
        if ($ace.AccessControlType -ne 'Allow') { continue }
        if (($ace.FileSystemRights -band $read) -ne $read) { continue }
        $aceSid = try { $ace.IdentityReference.Translate([System.Security.Principal.SecurityIdentifier]).Value }
        catch { $ace.IdentityReference.Value }
        if ($keep -contains $aceSid) { return $aceSid }
    }
    return $null
}

try {
    Write-Host "mode: $Mode"
    Write-Host "account: $userName ($sid)"
    Write-Host "scratch: $root"

    # A cluster as initdb leaves it: the directory protected to the account that
    # created it, and a file inside that inherits from it rather than carrying its
    # own entry. That inheritance is exactly what the old line destroyed.
    New-Item -ItemType Directory -Force -Path $pgData | Out-Null
    icacls $pgData /inheritance:r /grant:r "*${sid}:(OI)(CI)F" | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "could not protect the scratch pgdata (icacls exit $LASTEXITCODE)" }
    Set-Content -LiteralPath $conf -Value '# scratch postgresql.conf'
    icacls $pgData /T /grant "*${sid}:(OI)(CI)F" | Out-Null

    Write-Host "--- before: $conf ---"
    icacls $conf | ForEach-Object { Write-Host "  $_" }
    $before = Test-CanReadWithoutAdministrators -Path $conf
    if (-not $before) { throw "the scratch file is not readable before anything is applied, so the test proves nothing" }
    Write-Host "before: readable by $before"

    if ($Mode -eq 'Legacy') {
        # The line as it was, character for character.
        icacls $pgData /inheritance:r /grant '*S-1-5-18:F' '*S-1-5-32-544:F' `
            '*S-1-5-32-545:(OI)(CI)M' "*${sid}:(OI)(CI)M" /T | ForEach-Object { Write-Host "  $_" }
        if ($LASTEXITCODE -ne 0) { throw "the legacy icacls line failed (exit $LASTEXITCODE)" }
    }
    else {
        # The replacement: the directory, with inheritance, and nothing that
        # already exists rewritten.
        icacls $pgData /grant '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' `
            '*S-1-5-32-545:(OI)(CI)M' "*${sid}:(OI)(CI)M" | ForEach-Object { Write-Host "  $_" }
        if ($LASTEXITCODE -ne 0) { throw "the replacement icacls line failed (exit $LASTEXITCODE)" }
    }

    Write-Host "--- after: $conf ---"
    icacls $conf | ForEach-Object { Write-Host "  $_" }
    $after = Test-CanReadWithoutAdministrators -Path $conf
    if ($after) { Write-Host "after: readable by $after" } else { Write-Host "after: NOT readable without Administrators" }

    if ($Mode -eq 'Legacy') {
        if ($after) {
            Write-Host "FAIL the legacy line left the file readable ($after), so this test cannot see the defect it exists to catch"
            exit 1
        }
        Write-Host "OK   the legacy line strips the entry a cluster needs: the file is readable by nothing postgres keeps"
        exit 0
    }

    if (-not $after) {
        Write-Host "FAIL the replacement left the file unreadable without Administrators; postgres could not start"
        exit 1
    }
    Write-Host "OK   the replacement leaves the file readable by $after, which is what postgres keeps"

    # Idempotency: the same policy twice must leave the same ACL. That is the
    # property tonight proved was missing, since the second install broke a
    # working cluster.
    $first = (Get-Acl -LiteralPath $conf).Sddl
    icacls $pgData /grant '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' `
        '*S-1-5-32-545:(OI)(CI)M' "*${sid}:(OI)(CI)M" | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "the second application of the replacement failed (exit $LASTEXITCODE)" }
    $second = (Get-Acl -LiteralPath $conf).Sddl
    if ($first -ne $second) {
        Write-Host "FAIL applying the same policy twice changed the ACL"
        Write-Host "  first : $first"
        Write-Host "  second: $second"
        exit 1
    }
    Write-Host "OK   applying it twice leaves the same ACL (idempotent)"
    exit 0
}
finally {
    Remove-Scratch
}
