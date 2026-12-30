"""The pre-push hook has three states, and it used to have two.

WHY THIS TEST EXISTS. On 30 Dec 2026 the release-record workflow's publish push was refused with
"pre-push: REFUSED - red: gates (ran: lint)". Nothing was red. The runner had no node_modules and no
Python toolchain, so the gates stage could not run at all, and the hook called that a red - a sentence
that sends the reader to the wrong file, and the same defect this repository keeps finding in other
clothes: something asserting a state the tree does not have.

The hook is the thing that runs, so this test runs the hook rather than a copy of its logic. Each case
builds a throwaway git repository with the hook in place, a stubbed tools/preflight/pre-push.sh that
exits with a chosen code, and a PATH that has no node and no python3 - which is what a runner looks like.

Four branches, and the line and exit code asserted for each:
  a CI runner (GITHUB_ACTIONS/CI set)    -> "NOT RUN ... a runner's gates are the workflow's job", exit 0,
                                            and it names all five stages it did not run
  no node_modules, no runner             -> "NOT RUN" with the install command, then "REFUSED", exit 1
  node_modules and a passing gates stage -> the stage's own tail, exit 0
  node_modules and a failing gates stage -> "REFUSED - red: gates", exit 1

AND THE REDIRECT, which is the defect that made the first version of this fix wrong: pre-push.sh used to
run the register's needs report with `2>/dev/null` and then print "the needs report printed nothing" - the
reason discarded one line above the complaint. test_the_needs_report_s_stderr_reaches_the_log drives the
real pre-push.sh with a gate.mjs that fails and speaks, and asserts the words appear.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[2] / ".husky" / "pre-push"


def _repo(tmp_path: Path, *, node_modules: bool, stage_exit: int) -> Path:
    """A git repository shaped like this one, with a stubbed pre-push.sh."""
    root = tmp_path / "repo"
    (root / "tools" / "preflight").mkdir(parents=True)
    (root / ".husky").mkdir()
    shutil.copy2(HOOK, root / ".husky" / "pre-push")
    (root / ".husky" / "pre-push").chmod(0o755)

    stub = root / "tools" / "preflight" / "pre-push.sh"
    stub.write_text(
        "#!/usr/bin/env bash\n" 'echo "STUB stage: $2"\n' f"exit {stage_exit}\n",
        encoding="utf-8",
    )
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    if node_modules:
        (root / "apps" / "web" / "node_modules").mkdir(parents=True)
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    return root


# WHAT A RUNNER HAS, AND WHAT IT DOES NOT. The hook itself needs a shell, git and tail; it must NOT be
# able to find node, pnpm, python3, ruff or black, because that absence is the state under test. So PATH
# is a directory of symlinks to the shell tools and to nothing else.
_SHELL_TOOLS = (
    "sh",
    "bash",
    "git",
    "tail",
    "grep",
    "sed",
    "cat",
    "cut",
    "head",
    "wc",
    "sort",
    "env",
)


def _runner_path(root: Path) -> str:
    bin_dir = root / "runner-bin"
    bin_dir.mkdir(exist_ok=True)
    for name in _SHELL_TOOLS:
        found = shutil.which(name)
        if found:
            link = bin_dir / name
            if not link.exists():
                link.symlink_to(found)
    return str(bin_dir)


def _run_hook(root: Path, *, runner: bool = False) -> subprocess.CompletedProcess[str]:
    """Run the hook the way git runs it: from the repository root, with refs on stdin.

    PATH IS THE POINT. A runner has no node and no python3 in it, so the toolchain detection must see
    an absence - and it must not find this machine's own interpreters and conclude the tools are there.
    `runner=True` sets the two variables GitHub sets and nothing else, which is what the skip is keyed on.
    """
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in {"PHARMAOS_PYTHON", "HOME", "CI", "GITHUB_ACTIONS"}
    }
    env["PATH"] = _runner_path(root)
    env["HOME"] = str(root)
    if runner:
        env["GITHUB_ACTIONS"] = "true"
        env["CI"] = "true"
    return subprocess.run(
        [str(Path(env["PATH"]) / "sh"), ".husky/pre-push"],
        cwd=root,
        env=env,
        input="",
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_a_runner_skips_and_says_what_it_did_not_run(tmp_path: Path) -> None:
    """The runner skip is keyed on the environment, and it names every stage it did not run."""
    result = _run_hook(_repo(tmp_path, node_modules=True, stage_exit=0), runner=True)
    flat = " ".join(result.stderr.split())
    assert result.returncode == 0, result.stderr
    assert "this is a CI runner (GITHUB_ACTIONS/CI is set)" in flat
    assert "a runner's gates are the workflow's job, not this hook's" in flat
    assert "NOT RUN here, all of them: gates, lint, tree, db, web" in flat
    assert "pre-push: NOT RUN - runner" in flat
    assert "REFUSED" not in flat


def test_no_node_modules_without_a_runner_is_refused(tmp_path: Path) -> None:
    """A laptop with a broken install is not a runner: it is told to install, and it is stopped."""
    result = _run_hook(_repo(tmp_path, node_modules=False, stage_exit=0))
    assert result.returncode == 1, result.stderr
    assert (
        "NOT RUN  gates, lint  - apps/web/node_modules is absent; run: pnpm install --frozen-lockfile"
        in result.stderr
    )
    assert (
        "pre-push: REFUSED - the two stages this hook exists for could not run"
        in result.stderr
    )


def test_tools_present_and_green_proceeds(tmp_path: Path) -> None:
    result = _run_hook(_repo(tmp_path, node_modules=True, stage_exit=0))
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "== gates" in output
    assert "STUB stage: gates" in output
    assert "pre-push: green - ran: gates lint" in output


def test_tools_present_and_red_refuses(tmp_path: Path) -> None:
    """A stage that RAN and failed is a real red, and the message names it."""
    result = _run_hook(_repo(tmp_path, node_modules=True, stage_exit=1))
    assert result.returncode == 1, result.stderr
    assert "stage gates FAILED (exit 1)" in result.stderr
    assert "pre-push: REFUSED - red: gates" in result.stderr
    assert "NOT RUN  gates" not in result.stderr


@pytest.mark.parametrize("stage_exit,expected", [(0, 0), (1, 1)])
def test_the_two_states_with_tools_are_distinguished(
    tmp_path: Path, stage_exit: int, expected: int
) -> None:
    """The pair, side by side, so a future change cannot collapse them into one."""
    assert (
        _run_hook(_repo(tmp_path, node_modules=True, stage_exit=stage_exit)).returncode
        == expected
    )


def test_the_needs_report_s_stderr_reaches_the_log(tmp_path: Path) -> None:
    """THE REDIRECT THAT MADE THE FIRST VERSION OF THIS FIX WRONG.

    pre-push.sh ran the register's needs report as `node scripts/gate.mjs --needs --json 2>/dev/null` and
    then printed "the register's needs report printed nothing; nothing below it could be run" - the reason
    thrown away one line above the complaint, so no machine could ever say why. This drives the REAL
    pre-push.sh with a gate.mjs that fails and speaks, and asserts the words reach the log.
    """
    root = tmp_path / "repo"
    (root / "tools" / "preflight").mkdir(parents=True)
    (root / "apps" / "web" / "scripts").mkdir(parents=True)
    shutil.copy2(
        Path(__file__).resolve().parents[2] / "tools" / "preflight" / "pre-push.sh",
        root / "tools" / "preflight" / "pre-push.sh",
    )
    (root / "apps" / "web" / "scripts" / "gate.mjs").write_text(
        'console.error("boom: the register could not be read (planted by the redirect test)");\n'
        "process.exit(3);\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    # A RUNNER HAS NO GIT IDENTITY, AND THIS FAILED ON ONE. `git commit` returned 128 with "Please tell me
    # who you are" on the CI runner while passing on every laptop that has ever committed, because the
    # identity this test needs is the one the machine happens to carry. Passed explicitly here, so the
    # test measures the hook rather than the developer's ~/.gitconfig.
    subprocess.run(
        [
            "git",
            "-c",
            "user.email=pre-push-hook@test.invalid",
            "-c",
            "user.name=pre-push hook test",
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            "init",
        ],
        cwd=root,
        check=True,
    )

    env = dict(os.environ)
    env.pop("GITHUB_ACTIONS", None)
    result = subprocess.run(
        ["bash", "tools/preflight/pre-push.sh", "--stage", "gates"],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "the register's needs report itself failed; its own output follows" in output
    assert (
        "boom: the register could not be read (planted by the redirect test)" in output
    )
