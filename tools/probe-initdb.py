"""Can initdb create a cluster inside a pytest temp directory? Three arms, one run.

Why this exists. Eleven restore rows have been red on the Windows suite with:

    initdb: error: could not create directory "<parent>": File exists

for a target one level below that parent. The facts measured on run 51495125605
(24 Dec 2026) rule out the easy readings: the parent is a directory, it is writable
(the product had just created two entries inside it), the target did not exist, and
GetFileAttributesW(parent) returned 0x10 (FILE_ATTRIBUTE_DIRECTORY) with err 0. The
message names the parent only because pg_mkdir_p leaves the caller's buffer truncated
at the component that refused, so the message is not evidence about the argument.

What is left is a difference between two directories that look identical: the workflow's
own scratch cluster, `%TEMP%\\pharmaos-qa-<hex>`, is created by initdb successfully on
every run, and every target inside a pytest temp directory fails. This probe puts both
shapes in one run, with the same binaries, so the answer does not cost another suite
cycle:

  A   nothing pre-created            %TEMP%\\pgprobe-<hex>\\a\\b   (two missing ancestors)
  A2  the same shape at C:\\pgprobe   C:\\pgprobe\\a\\b             (parent pre-created, A's control)
  B   a parent made with os.mkdir    %TEMP%\\pgprobe-<hex>\\fresh\\source-parent\\source
  D   a parent made by mkdtemp       <tempfile.mkdtemp()>\\source    (what pytest's tmp_path does)
  F   the TARGET pre-created empty    %TEMP%\\pgprobe-<hex>\\precreated\\target

F is the one the fix depends on and none of the others answers it: initdb accepts an existing
EMPTY directory ("Present but empty, fix permissions and use it", initdb.c create_data_directory
case 1), and that path never calls pg_mkdir_p - the function whose EEXIST tolerance is refusing
us. If F is green, creating the empty staging directory ourselves is confirmed as behaviour we
can rely on; if F is red, the earlier reading stands and this needs another route, not a
workaround.

A and A2 differ only in the ancestor that is missing, so if they disagree the ingredient is a
missing ancestor rather than a fresh one - a different fix. B and D differ only in the creator,
which is the other candidate. And because a creator writes an ACL as well as a directory, the
probe prints `icacls` for a pytest-created parent and for the workflow's own pharmaos-qa
directory side by side: if the owner or the inherited entries differ, the ingredient is named
in one command instead of a bisect.

and for each, the attributes of every ancestor, with the reparse-point bit (0x400) named
explicitly rather than inferred from a 0x10 that only describes the last component.

Read the result like this: A green and B or C red means the ingredient is the freshly
created parent and the fix belongs in the harness. All three red means the volume or the
PostgreSQL build on that machine, and the eleven rows have been blaming the product for a
machine. All three green means pytest does something to its own directories that these
three do not reproduce, and the next bisect starts from what pytest does.

Exit code is 0 whatever initdb does - this is a measurement, not a gate. A probe that
fails the build when its subject fails cannot report a finding.
"""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

FILE_ATTRIBUTE_DIRECTORY = 0x10
FILE_ATTRIBUTE_REPARSE_POINT = 0x400
INVALID_FILE_ATTRIBUTES = 0xFFFFFFFF


def find_initdb() -> Path:
    """The binaries the runner already has, derived from the directory, never hardcoded."""
    candidates: list[Path] = []
    env_bin = os.environ.get("PG_BIN_DIR")
    if env_bin:
        candidates.append(Path(env_bin))
    program_files = os.environ.get("ProgramFiles", r"C:\Program Files")
    candidates.append(Path(program_files) / "PostgreSQL" / "17" / "bin")
    scoop = Path.home() / "scoop" / "apps" / "postgresql" / "current" / "bin"
    candidates.append(scoop)
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        if entry:
            candidates.append(Path(entry))
    for directory in candidates:
        exe = directory / ("initdb.exe" if os.name == "nt" else "initdb")
        if exe.is_file():
            return exe
    raise SystemExit(
        "no initdb found: looked in PG_BIN_DIR, Program Files\\PostgreSQL\\17\\bin, "
        "scoop and PATH. This probe measures the PostgreSQL the suite would use, so it "
        "does not install one."
    )


def attributes(path: Path) -> tuple[int, int]:
    """GetFileAttributesW, and the error when it fails. 0xFFFFFFFF is not a directory."""
    if os.name != "nt":  # pragma: no cover - the probe exists for Windows
        return (0, 0)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    call = kernel32.GetFileAttributesW
    call.restype = ctypes.c_uint32
    call.argtypes = [ctypes.c_wchar_p]
    value = call(str(path))
    return (value, ctypes.get_last_error() if value == INVALID_FILE_ATTRIBUTES else 0)


def describe(path: Path) -> str:
    attrs, error = attributes(path)
    reparse = (
        "yes"
        if attrs != INVALID_FILE_ATTRIBUTES and attrs & FILE_ATTRIBUTE_REPARSE_POINT
        else "no"
    )
    return (
        f"attrs={attrs:#010x} err={error} dir={'yes' if attrs != INVALID_FILE_ATTRIBUTES and attrs & FILE_ATTRIBUTE_DIRECTORY else 'no'} "
        f"reparse={reparse} exists={path.exists()} real={os.path.realpath(path)}"
    )


def run_initdb(initdb: Path, target: Path) -> tuple[int, str]:
    """initdb exactly as the product calls it, minus the password file."""
    command = [
        str(initdb),
        "-D",
        str(target),
        "-U",
        "postgres",
        "-A",
        "trust",
        "-E",
        "UTF8",
        "--no-sync",
    ]
    completed = subprocess.run(  # noqa: S603 - the resolved path of the runner's own initdb
        command, capture_output=True, text=True, check=False, timeout=300
    )
    output = (completed.stdout or "") + (completed.stderr or "")
    return completed.returncode, output.strip()


def ancestors(path: Path) -> list[Path]:
    chain: list[Path] = []
    current = path
    while True:
        chain.append(current)
        if current.parent == current:
            break
        current = current.parent
    return list(reversed(chain))


def grant_account(path: Path) -> str:
    """Give the running account an inheritable full-control ACE on `path`. Windows only."""
    if os.name != "nt":  # pragma: no cover - the probe exists for Windows
        return "not needed on this platform"
    account = os.environ.get("USERNAME")
    domain = os.environ.get("USERDOMAIN")
    if not account:
        return "no USERNAME to grant"
    who = f"{domain}\\{account}" if domain else account
    path.mkdir(parents=True, exist_ok=True)
    completed = subprocess.run(  # noqa: S603, S607 - icacls ships with Windows
        ["icacls", str(path), "/grant", f"{who}:(OI)(CI)F"],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    detail = " ".join((completed.stdout or completed.stderr or "").split())
    return f"{who} on {path}: rc={completed.returncode} {detail}"


def print_acls(root: Path, mkdtemp_parent: Path) -> None:
    """icacls side by side: a pytest-shaped parent, a mkdtemp parent, the workflow's own."""
    if os.name != "nt":  # pragma: no cover - the probe exists for Windows
        return
    watched: list[Path] = [root, root / "fresh" / "source-parent", mkdtemp_parent]
    for candidate in Path(tempfile.gettempdir()).glob("pharmaos-qa-*"):
        watched.append(candidate)
    for candidate in Path(tempfile.gettempdir()).glob("pytest-*"):
        watched.append(candidate)
    for path in watched:
        if not path.exists():
            continue
        completed = subprocess.run(  # noqa: S603, S607 - icacls ships with Windows
            ["icacls", str(path)],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        print(f"ICACLS {path}")
        for line in (completed.stdout or completed.stderr or "").splitlines():
            print(f"  | {line}")
        print()


def main() -> int:
    initdb = find_initdb()
    temp_root = Path(tempfile.gettempdir())
    print(f"initdb: {initdb}")
    print(f"temp root: {temp_root}  {describe(temp_root)}")
    print()

    root = temp_root / f"pgprobe-{uuid.uuid4().hex[:8]}"
    root.mkdir()
    c_root = Path("C:/pgprobe") if os.name == "nt" else Path("/pgprobe")
    mkdtemp_parent = Path(tempfile.mkdtemp(prefix="pgprobe-mkdtemp-"))

    # The third field is what the probe does before initdb runs:
    #   none          hand initdb a path whose parent exists and whose target does not
    #   precreate     make the target itself, empty, a moment before the exec
    #   grant_parent  give the running account an inheritable ACE on the parent
    arms: list[tuple[str, Path, str]] = [
        ("A nothing pre-created", root / "a" / "b", "none"),
        ("A2 C:/pgprobe, parent pre-created", c_root / "a" / "b", "none"),
        (
            "B parent made with os.mkdir",
            root / "fresh" / "source-parent" / "source",
            "none",
        ),
        ("D parent made by mkdtemp", mkdtemp_parent / "source", "none"),
        (
            "F target pre-created, plain parent",
            root / "precreated" / "target",
            "precreate",
        ),
        (
            "G target pre-created, mkdtemp parent",
            mkdtemp_parent / "precreated" / "target",
            "precreate",
        ),
        (
            "H mkdtemp parent, account granted on the parent",
            mkdtemp_parent / "granted" / "target",
            "grant_parent",
        ),
    ]
    # A2's control: the parent of the target exists, made a moment before. This is A with one
    # fewer missing ancestor, so a difference between A and A2 is about the missing ancestor.
    c_ready = False
    try:
        (c_root / "a").mkdir(parents=True)
        c_ready = True
    except OSError as exc:
        print(f"ARM A2 cannot run: {c_root / 'a'} could not be created ({exc})")
    if not c_ready:
        arms = [arm for arm in arms if not arm[0].startswith("A2")]
    # B's parent exists before initdb runs, made the way a test fixture makes one.
    (root / "fresh" / "source-parent").mkdir(parents=True)

    failures = 0
    for name, target, kind in arms:
        print(f"ARM {name}")
        print(f"  target {target}")
        if kind in {"precreate", "grant_parent"}:
            # THE TARGET ITSELF, EMPTY, MADE BY US A MOMENT BEFORE THE EXEC. This is the shape the
            # fix would ship: initdb adopts an empty directory instead of creating one.
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.mkdir()
                print("  pre-created the target as an empty directory: yes")
            except OSError as exc:
                print(f"  pre-created the target: FAILED {exc}")
        if kind == "grant_parent":
            # THE ACCOUNT, NAMED ON THE PARENT. A directory made by tempfile.mkdtemp carries SYSTEM,
            # Administrators and OWNER RIGHTS and no ACE for the account running the process; one made
            # by os.mkdir carries the account explicitly. This arm says whether that is the whole cause.
            print(f"  grant on the parent: {grant_account(target.parent)}")
        print(f"  parent {target.parent}  {describe(target.parent)}")
        for step in ancestors(target.parent):
            print(f"    ancestor {step}  {describe(step)}")
        code, output = run_initdb(initdb, target)
        verdict = "created the cluster" if code == 0 else "FAILED"
        print(f"  initdb rc={code} {verdict}")
        if output:
            tail = output.splitlines()
            for line in tail[-12:]:
                print(f"    | {line}")
        if code != 0:
            failures += 1
        print()

    print(
        f"SUMMARY {len(arms) - failures} of {len(arms)} arms created a cluster; {failures} failed"
    )
    print()
    print_acls(root, mkdtemp_parent)

    shutil.rmtree(root, ignore_errors=True)
    shutil.rmtree(mkdtemp_parent, ignore_errors=True)
    if c_root.exists():
        shutil.rmtree(c_root, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
