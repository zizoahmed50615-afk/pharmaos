"""The dependency scan must fail on an npm advisory, not only on a PyPI one.

Until 2026-12-20 it collected npm advisories and never added them to the failing list, so a
high advisory on a shipped npm package printed a line and exited 0. The test does not touch the
network: it stubs the OSV response and asserts the exit code, because the defect was in which
results count, not in how they are fetched.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("dependency_scan", ROOT / "tools" / "dependency_scan.py")


def _scan_with(results: list[dict], monkeypatch, *, python_pkgs=None, npm_pkgs=None):
    module = importlib.util.module_from_spec(SPEC)
    sys.modules["dependency_scan"] = module
    SPEC.loader.exec_module(module)
    monkeypatch.setattr(module, "python_pins", lambda: python_pkgs or [])
    monkeypatch.setattr(module, "npm_runtime_packages", lambda: npm_pkgs or [])
    payload = mock.MagicMock()
    payload.__enter__.return_value.read.return_value = __import__("json").dumps({"results": results}).encode()
    with mock.patch.object(module.urllib.request, "urlopen", return_value=payload):
        return module.main([])


def test_a_high_advisory_on_a_shipped_npm_package_fails_the_scan(monkeypatch) -> None:
    code = _scan_with(
        [{"vulns": [{"id": "GHSA-aaaa", "database_specific": {"severity": "HIGH"}}]}],
        monkeypatch,
        npm_pkgs=[("fast-uri", "3.1.9")],
    )
    assert code == 1


def test_a_moderate_advisory_on_a_shipped_npm_package_does_not_fail(monkeypatch) -> None:
    code = _scan_with(
        [{"vulns": [{"id": "GHSA-bbbb", "database_specific": {"severity": "MODERATE"}}]}],
        monkeypatch,
        npm_pkgs=[("fast-uri", "3.1.9")],
    )
    assert code == 0


def test_an_advisory_with_no_stated_severity_fails_closed(monkeypatch) -> None:
    code = _scan_with(
        [{"vulns": [{"id": "GHSA-cccc"}]}], monkeypatch, python_pkgs=[("requests", "2.32.0")]
    )
    assert code == 1


def test_a_clean_scan_exits_zero(monkeypatch) -> None:
    code = _scan_with([{}], monkeypatch, npm_pkgs=[("fast-uri", "3.1.9")])
    assert code == 0
