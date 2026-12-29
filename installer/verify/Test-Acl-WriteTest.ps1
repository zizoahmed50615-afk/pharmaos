# Test-Acl-WriteTest.ps1 - proves the one ACL write test answers correctly, and that it is still one.
#
# Run before the acceptance gate. Two halves:
#   1. the vectors: a read-and-execute ACE must NOT count as writable (that is the defect that failed
#      TG.3/TG.4 at defffda2 on a correct ACL), and the bits that do change a file must count;
#   2. the copies: neither the installer nor the acceptance gate may carry its own predicate again.
#      A grep, not a comment - the whole reason this file exists is that a comment asking two copies to
#      stay in step did not.
#
# Exit 0 when both halves pass, 1 otherwise, and every line says which case it checked.

$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$shared = Join-Path $here '..\till-gateway\AclWriteTest.ps1'
# `Join-Path $shared` with one argument is not a path: Join-Path needs a ChildPath, and PowerShell failed
# the step at line 15 with "Cannot process command because of one or more missing mandatory parameters".
# Dot-source the resolved path itself.
. $shared

$failures = 0
foreach ($vector in Get-AclWriteTestVectors) {
    $actual = Test-RightsCanChange -Rights $vector.Rights
    $ok = ($actual -eq $vector.ExpectChange)
    if (-not $ok) { $failures += 1 }
    Write-Output ('{0}  acl-write-test  {1}  expected={2} actual={3}' -f $(if ($ok) { 'PASS' } else { 'FAIL' }), $vector.Name, $vector.ExpectChange, $actual)
}

# A FUNCTION THAT ANSWERS THE SAME TO EVERYTHING MUST NOT PASS: if every vector agreed with a constant
# answer, the vectors prove nothing. Read-and-execute must be false and Modify must be true, which is a
# contradiction for any constant.
$rx = Test-RightsCanChange -Rights ([System.Security.AccessControl.FileSystemRights]::ReadAndExecute)
$mod = Test-RightsCanChange -Rights ([System.Security.AccessControl.FileSystemRights]::Modify)
$discriminates = (-not $rx) -and $mod
if (-not $discriminates) { $failures += 1 }
Write-Output ('{0}  acl-write-test-discriminates  the test answers differently for a read grant and a write grant' -f $(if ($discriminates) { 'PASS' } else { 'FAIL' }))

$carriers = @(
    (Join-Path $here '..\till-gateway\Install-TillGatewayHelper.ps1'),
    (Join-Path $here 'Verify-TillGateway.ps1')
)
foreach ($carrier in $carriers) {
    $text = Get-Content -LiteralPath $carrier -Raw
    $names = (Split-Path $carrier -Leaf)
    $uses = $text -match 'AclWriteTest\.ps1'
    $ownPredicate = ($text -match 'FileSystemRights\]::Modify') -or ($text -match 'FileSystemRights\]::WriteDac') -or ($text -match 'FileSystemRights\]::WriteOwner')
    $ok = $uses -and (-not $ownPredicate)
    if (-not $ok) { $failures += 1 }
    Write-Output ('{0}  one-copy  {1}  uses-the-shared-test={2} carries-its-own-predicate={3}' -f $(if ($ok) { 'PASS' } else { 'FAIL' }), $names, $uses, $ownPredicate)
}

if ($failures -gt 0) {
    Write-Output ('FAIL  acl-write-test: {0} case(s) failed' -f $failures)
    exit 1
}
Write-Output 'PASS  acl-write-test: the write test answers correctly on every vector, and there is one copy of it'
exit 0
