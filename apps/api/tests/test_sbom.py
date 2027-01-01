"""F-07a — the SBOM has to describe what ships, or it is worse than nothing.

A bill of materials that quietly omits a dependency is a false assurance: an
advisory scan runs against it, comes back clean, and the missing library is
exactly the one with the CVE. So these tests check the generator against the
repository's own manifests and lockfile, and check that it refuses to produce a
document it cannot fill in.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = REPO_ROOT / "apps" / "api" / "scripts" / "generate_sbom.py"


def _load_generator():
    spec = importlib.util.spec_from_file_location("generate_sbom", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


generate_sbom = _load_generator()


def _fake_repo(
    tmp_path: Path, *, api_dependency: str, web_dependencies: dict[str, str], lock_body: str
) -> Path:
    (tmp_path / "apps" / "api").mkdir(parents=True)
    (tmp_path / "apps" / "api" / "pyproject.toml").write_text(
        "[project]\n"
        'name = "pharmaos-api"\n'
        'version = "1.0.0"\n'
        f'dependencies = ["{api_dependency}"]\n',
        encoding="utf-8",
    )
    (tmp_path / "apps" / "web").mkdir(parents=True)
    (tmp_path / "apps" / "web" / "package.json").write_text(
        json.dumps({"name": "web", "dependencies": web_dependencies}), encoding="utf-8"
    )
    (tmp_path / "pnpm-lock.yaml").write_text(lock_body, encoding="utf-8")
    return tmp_path


LOCK_OK = """lockfileVersion: '9.0'

importers:

  apps/web:
    dependencies:
      next:
        specifier: 15.1.0
        version: 15.1.0(react@19.0.0)

packages:

  next@15.1.0:
    resolution: {integrity: sha512-AAAA}
"""


def test_every_declared_dependency_is_in_the_sbom() -> None:
    document = generate_sbom.build(REPO_ROOT)
    components = {(c["name"], c["version"]) for c in document["components"]}

    api = tomllib.loads((REPO_ROOT / "apps" / "api" / "pyproject.toml").read_text(encoding="utf-8"))
    for raw in api["project"]["dependencies"]:
        name, _, version = raw.partition("==")
        assert (name.split("[", 1)[0], version.strip()) in components, raw

    importers, links, _packages = generate_sbom.parse_pnpm_lock(
        (REPO_ROOT / "pnpm-lock.yaml").read_text(encoding="utf-8")
    )
    for app, manifest in generate_sbom._js_manifests(REPO_ROOT).items():
        if app not in importers:
            continue
        resolved = importers[app]
        local = links.get(app, {})
        for section in ("dependencies", "devDependencies"):
            for name, specifier in manifest.get(section, {}).items():
                if name in local:
                    # Built from this repository, so it is not a component.
                    assert (name, local[name]) not in components
                    continue
                assert (name, resolved[name]) in components, f"{app}: {name}@{specifier}"


def test_components_are_well_formed() -> None:
    document = generate_sbom.build(REPO_ROOT)
    assert document["bomFormat"] == "CycloneDX"
    assert document["specVersion"] == "1.5"
    refs = [component["bom-ref"] for component in document["components"]]
    assert len(refs) == len(set(refs)), "duplicate bom-ref"
    for component in document["components"]:
        assert component["name"] and component["version"]
        assert component["purl"].startswith(("pkg:pypi/", "pkg:npm/"))
        assert component["purl"].endswith("@" + component["version"])
    # The breached-password list is data, not a dependency, but a document with
    # no python and no npm component would still pass the assertions above.
    assert any(component["purl"].startswith("pkg:pypi/") for component in document["components"])
    assert any(component["purl"].startswith("pkg:npm/") for component in document["components"])


def test_refuses_an_unpinned_python_dependency(tmp_path: Path) -> None:
    repo = _fake_repo(
        tmp_path,
        api_dependency="fastapi>=0.139",
        web_dependencies={"next": "15.1.0"},
        lock_body=LOCK_OK,
    )
    with pytest.raises(SystemExit) as excinfo:
        generate_sbom.build(repo)
    assert "unpinned dependency" in str(excinfo.value)


def test_refuses_a_dependency_the_lockfile_does_not_resolve(tmp_path: Path) -> None:
    repo = _fake_repo(
        tmp_path,
        api_dependency="fastapi==0.139.0",
        web_dependencies={"next": "15.1.0", "left-pad": "1.3.0"},
        lock_body=LOCK_OK,
    )
    with pytest.raises(SystemExit) as excinfo:
        generate_sbom.build(repo)
    assert "left-pad" in str(excinfo.value)
    assert "not resolved" in str(excinfo.value)


def test_lockfile_reader_handles_scoped_packages_and_peer_suffixes() -> None:
    importers, links, packages = generate_sbom.parse_pnpm_lock("""lockfileVersion: '9.0'

importers:

  apps/web:
    dependencies:
      '@types/node':
        specifier: 22.10.2
        version: 22.10.2
    devDependencies:
      local:
        specifier: workspace:*
        version: link:../../packages/local

packages:

  '@types/node@22.10.2':
    resolution: {integrity: sha512-BBBB}
  next@15.1.0(react@19.0.0):
    resolution: {integrity: sha512-CCCC}
""")
    assert importers["apps/web"] == {"@types/node": "22.10.2"}
    assert links["apps/web"] == {"local": "link:../../packages/local"}
    assert packages == [
        {"name": "@types/node", "version": "22.10.2", "integrity": "sha512-BBBB"},
        {"name": "next", "version": "15.1.0", "integrity": "sha512-CCCC"},
    ]


def test_cli_writes_a_valid_document_and_check_mode_validates(tmp_path: Path) -> None:
    out = tmp_path / "sbom.json"
    written = subprocess.run(
        [sys.executable, str(SCRIPT), "--out", str(out), "--pretty"],
        capture_output=True,
        text=True,
        check=False,
        timeout=180,
    )
    assert written.returncode == 0, written.stderr
    document = json.loads(out.read_text(encoding="utf-8"))
    assert len(document["components"]) > 50

    checked = subprocess.run(
        [sys.executable, str(SCRIPT), "--check"],
        capture_output=True,
        text=True,
        check=False,
        timeout=180,
    )
    assert checked.returncode == 0, checked.stderr
    assert "complete" in checked.stdout


def test_the_committed_sbom_names_a_licence_for_every_component_it_can():
    """V4-0-OSS-011 asks the SBOM for licences, and a field on three components is not an answer.

    The document is committed, so this reads the committed copy rather than regenerating: the
    question is what a reader of this repository gets, and the drift gate is what keeps the copy
    current. Every component must either carry a licence or be named in the document's own
    `pharmaos:licence-missing` property - so a gap is listed where a reader looks, not left to be
    discovered by whoever needs it.
    """
    document = json.loads((REPO_ROOT / "apps/api" / "pharmaos-sbom.cdx.json").read_text("utf-8"))
    components = document["components"]
    properties = {p["name"]: p["value"] for p in document["metadata"].get("properties", [])}
    named = [
        p
        for p in document["metadata"].get("properties", [])
        if p["name"] == "pharmaos:licence-missing"
    ]
    without = {c["bom-ref"] for c in components if not c.get("licenses")}

    assert components, "the committed SBOM has no components at all"
    assert without == {p["value"] for p in named}, (
        "a component with no licence must be named in pharmaos:licence-missing: "
        f"unlisted {sorted(without - {p['value'] for p in named})}, "
        f"listed but licensed {sorted({p['value'] for p in named} - without)}"
    )
    covered = len(components) - len(without)
    assert (
        properties.get("pharmaos:licence-coverage")
        == f"{covered}/{len(components)} components name a licence"
    )
    # AND THE COVERAGE IS NOT ALLOWED TO SLIDE. 1359 of 1366 is the number this tree measures; a
    # change that drops it means a dependency arrived without a licence entry, which is the thing
    # the map and this test exist to catch.
    assert covered >= 1359, f"only {covered} of {len(components)} components name a licence"
