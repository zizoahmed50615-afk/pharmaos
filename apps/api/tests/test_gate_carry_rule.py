"""
The carry rule compares EVERY path the gate measures, not one of them.

THE DEFECT THIS PINS. `certified_ancestor_with_same_api` asked whether `apps/api` was byte-
identical and handed an ancestor's certificate over on that answer alone, while gate-image.yml
triggers on four path patterns - supabase/migrations/**, apps/api/**, Dockerfile.gate and its own
workflow file - and its header says one of the tests inside the image walks the migrations. A
commit touching ONLY supabase/migrations therefore inherited a certificate for a migrations tree
that certificate had never seen, with no diff, no annotation and no red.

Both directions are asserted here, because a rule widened in one direction and narrowed in the
other is the same defect wearing the fix's clothes: a web-only change must still inherit, and a
migrations-only change must not.
"""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "apps" / "api" / "scripts" / "gate_last_green.py"


def _load():
    spec = importlib.util.spec_from_file_location("gate_last_green_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _git(root: Path, *args: str) -> str:
    return subprocess.run(  # noqa: S603 - fixed arguments, resolved interpreter and path
        ["git", *args],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    ).stdout.strip()


def _commit(root: Path, message: str) -> str:
    subprocess.run(  # noqa: S603
        [
            "git",
            "-c",
            "user.email=carry-rule@test.invalid",
            "-c",
            "user.name=carry rule test",
            "commit",
            "-q",
            "-m",
            message,
        ],
        cwd=root,
        check=True,
        capture_output=True,
        timeout=60,
    )
    return _git(root, "rev-parse", "HEAD")


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "apps" / "api").mkdir(parents=True)
    (root / "apps" / "web").mkdir(parents=True)
    (root / "supabase" / "migrations").mkdir(parents=True)
    (root / ".github" / "workflows").mkdir(parents=True)
    (root / "apps" / "api" / "app.py").write_text("x = 1\n", encoding="utf-8")
    (root / "apps" / "web" / "page.tsx").write_text("export {}\n", encoding="utf-8")
    (root / "supabase" / "migrations" / "001_init.sql").write_text("select 1;\n", encoding="utf-8")
    (root / "Dockerfile.gate").write_text("FROM python:3.12\n", encoding="utf-8")
    (root / ".github" / "workflows" / "gate-image.yml").write_text("name: gate\n", encoding="utf-8")
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    return root


def test_a_web_only_commit_carries_the_same_measured_trees(repo: Path) -> None:
    module = _load()
    _commit(repo, "base")
    before = module._measured_tree_ids(repo, _git(repo, "rev-parse", "HEAD"))
    (repo / "apps" / "web" / "page.tsx").write_text("export const a = 1;\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _commit(repo, "web only")
    after = module._measured_tree_ids(repo, _git(repo, "rev-parse", "HEAD"))
    assert before is not None and after is not None
    assert before == after, "a web-only change must leave every measured tree identical"


def test_a_migrations_only_commit_does_not(repo: Path) -> None:
    module = _load()
    _commit(repo, "base")
    before = module._measured_tree_ids(repo, _git(repo, "rev-parse", "HEAD"))
    (repo / "supabase" / "migrations" / "001_init.sql").write_text("select 2;\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _commit(repo, "migrations only")
    after = module._measured_tree_ids(repo, _git(repo, "rev-parse", "HEAD"))
    assert before is not None and after is not None
    assert before != after, (
        "a migrations-only change must NOT carry an ancestor's certificate: the gate measures that "
        "tree and the certificate never saw it"
    )


def test_the_workflow_file_alone_also_breaks_the_carry(repo: Path) -> None:
    module = _load()
    _commit(repo, "base")
    before = module._measured_tree_ids(repo, _git(repo, "rev-parse", "HEAD"))
    (repo / ".github" / "workflows" / "gate-image.yml").write_text(
        "name: gate2\n", encoding="utf-8"
    )
    _git(repo, "add", "-A")
    _commit(repo, "workflow only")
    after = module._measured_tree_ids(repo, _git(repo, "rev-parse", "HEAD"))
    assert before is not None and after is not None
    assert before != after
