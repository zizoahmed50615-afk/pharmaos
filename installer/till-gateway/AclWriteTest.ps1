# AclWriteTest.ps1 - the one implementation of "can this ACE change the file?".
#
# WHY THIS FILE EXISTS. The predicate lived twice: once in Install-TillGatewayHelper.ps1, which checks
# the ACL it just wrote, and once in installer/verify/Verify-TillGateway.ps1, which is the acceptance
# gate. Both tested `$rights -band [FileSystemRights]::Modify`, which is non-zero for a READ-AND-EXECUTE
# grant - Modify is read plus write plus execute plus delete, and they share ReadData and ReadPermissions
# - so both called a correct ACL writable. The installer's copy was corrected on 22 Dec and the
# acceptance copy was not, so the installer passed and the gate failed on the same ACL at defffda2:
# one fix, two copies, one of them still wrong. A comment saying "keep these in step" is not a guard.
#
# So there is one function and both scripts call it, and installer/verify/Test-Acl-WriteTest.ps1 proves
# the vectors below AND proves neither script carries its own copy again. That guard is the point: the
# next person who needs a write test has nowhere to write a second one.
#
# THE BITS THAT ACTUALLY CHANGE A FILE. WriteDac and WriteOwner are NOT members of FileSystemRights -
# `[FileSystemRights]::WriteDac` throws - and they never fired in the old predicate only because Modify
# matched first and -or short-circuits. The DAC pair is spelled ChangePermissions and TakeOwnership.

function Test-RightsCanChange {
    [CmdletBinding()]
    [OutputType([bool])]
    param(
        [Parameter(Mandatory = $true)]
        [System.Security.AccessControl.FileSystemRights]$Rights
    )

    $bits = [System.Security.AccessControl.FileSystemRights]
    return [bool](
        ($Rights -band $bits::Write) -or
        ($Rights -band $bits::CreateFiles) -or
        ($Rights -band $bits::Delete) -or
        ($Rights -band $bits::DeleteSubdirectoriesAndFiles) -or
        ($Rights -band $bits::ChangePermissions) -or
        ($Rights -band $bits::TakeOwnership)
    )
}

# The fixed vectors the guard runs. A read-and-execute ACE is the case that was wrong in the field, so it
# is first; the true cases are here so a function that answered "no" to everything cannot pass.
function Get-AclWriteTestVectors {
    $bits = [System.Security.AccessControl.FileSystemRights]
    return @(
        [pscustomobject]@{ Name = 'ReadAndExecute (what icacls granted at defffda2)'; Rights = $bits::ReadAndExecute; ExpectChange = $false },
        [pscustomobject]@{ Name = 'Read'; Rights = $bits::Read; ExpectChange = $false },
        [pscustomobject]@{ Name = 'Synchronize only'; Rights = $bits::Synchronize; ExpectChange = $false },
        [pscustomobject]@{ Name = 'Write'; Rights = $bits::Write; ExpectChange = $true },
        [pscustomobject]@{ Name = 'Modify'; Rights = $bits::Modify; ExpectChange = $true },
        [pscustomobject]@{ Name = 'FullControl'; Rights = $bits::FullControl; ExpectChange = $true },
        [pscustomobject]@{ Name = 'ChangePermissions'; Rights = $bits::ChangePermissions; ExpectChange = $true },
        [pscustomobject]@{ Name = 'TakeOwnership'; Rights = $bits::TakeOwnership; ExpectChange = $true }
    )
}
