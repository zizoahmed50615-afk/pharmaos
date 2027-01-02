"""Wave 1 §1 — the UI must not fetch anything from the internet.

"Offline-first" fails the first time a page pulls a font, an icon pack or a
script from a CDN: the pharmacy's screen renders half-broken exactly when the
line is down. The installer ships the whole frontend, so every asset has to be
local. This is a static guard over the shipped source trees; a deliberate
exception has to say so with an `offline-audit-allow` marker on the line.
"""

import re
from pathlib import Path
from urllib.parse import urlsplit

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[3]

_SCANNED_TREES = (
    _REPO_ROOT / "apps" / "web" / "src",
    _REPO_ROOT / "packages" / "ui" / "src",
    _REPO_ROOT / "apps" / "web" / "public",
    _REPO_ROOT / "apps" / "desktop" / "resources",
)

_SUFFIXES = {".ts", ".tsx", ".js", ".mjs", ".css", ".html"}

_REMOTE_MARKERS = (
    "http://",
    "https://",
    "fonts.googleapis.com",
    "fonts.gstatic.com",
    "unpkg.com",
    "cdn.jsdelivr.net",
    "cdnjs.cloudflare.com",
)

_ALLOW_MARKER = "offline-audit-allow"

#: Lines allowed to name a remote host, by exact text, with the reason beside
#: each. The About screen cites the Egyptian catalogue source and RxNorm; for
#: CC BY 4.0 the URI has to be readable and typeable, so the link is a licence
#: condition rather than a network dependency, and nothing on that page is ever
#: fetched. The About page's own comment has pointed at this list since it was
#: written and the list did not exist, so the guard went red on a legal
#: obligation - and the tempting fix was to delete the attribution.
#:
#: By exact string, never by host or by shape: widening this takes an edit
#: someone has to justify in the diff, which is the whole point of it being a
#: list here rather than a pattern.
_ALLOWED_REMOTE_LINES = {
    "const CATALOG_URI = 'https://github.com/mahmoudfalous/eg-drugs';",
    "const RXNORM_URI = 'https://www.nlm.nih.gov/research/umls/rxnorm/';",
}

# A URL with a scheme. The bare-domain markers above stay as they are; this only
# classifies the hosts that appear inside an actual URL, so a loopback origin can
# be told apart from a remote one instead of refusing both.
_URL_RE = re.compile(r"(?:https?|wss?)://[^\s\"'`)<>{}\[\]]+", re.IGNORECASE)
_REMOTE_DOMAIN_MARKERS = tuple(marker for marker in _REMOTE_MARKERS if "://" not in marker)

# This machine. A till talking to the API on its own box is offline-first by
# definition: no packet leaves the pharmacy. Anything else is remote.
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


#: A test file is not shipped. Vitest files live beside the source they test, and a test that
#: passes an origin as fixture data (`redirectToLogin('http://till.local:3100/login/submit')`)
#: names a host without ever fetching it. Next bundles what the routes import; a `.test.ts`
#: beside a module is not in that graph. Scanning them turned this guard red on two lines of
#: fixture data in `login-submit.test.ts` while the module under test reaches only 127.0.0.1.
#: Excluded by shape, and only by shape - a source file carrying the same string still trips.
_TEST_FILE_SUFFIXES = (".test.ts", ".test.tsx", ".spec.ts", ".spec.tsx")
_TEST_DIRS = frozenset({"__tests__", "tests"})

#: The population, as a number this guard can be held to. A guard is only worth its
#: verdict on the files it actually opened: tonight's recurring defect was a check whose
#: population had silently stopped containing the thing it claimed to cover (a manifest
#: writer blind to subdirectories, a label check measuring a token's presence, a run
#: filter reading a stale index). The exclusion above is itself a population change, so
#: the count is printed and floored here: a tree, a suffix or a file that disappears makes
#: this red until someone lowers the number in the diff and says why.
POPULATION_FLOOR = 204


def _is_test_file(relative: Path) -> bool:
    if relative.name.endswith(_TEST_FILE_SUFFIXES):
        return True
    return any(part in _TEST_DIRS for part in relative.parts[:-1])


def _files(roots: tuple[Path, ...] = _SCANNED_TREES) -> list[Path]:
    """Every shipped source file under `roots`. `roots` is a parameter so the population
    itself can be tested on a tree built for it, not only on the repository."""
    found: list[Path] = []
    for tree in roots:
        if not tree.is_dir():
            continue
        for path in tree.rglob("*"):
            if not path.is_file() or path.suffix not in _SUFFIXES:
                continue
            if _is_test_file(path.relative_to(tree)):
                continue
            found.append(path)
    return found


def _host_of(url: str) -> str:
    """The host of one URL, lowercased, without userinfo or port."""
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:  # pragma: no cover - malformed IPv6 literal
        return ""


def _remote_hosts_in(line: str) -> list[str]:
    """Every host named in the line that is not this machine."""
    remote = [
        host
        for host in (_host_of(match.group(0)) for match in _URL_RE.finditer(line))
        if host and host not in _LOOPBACK_HOSTS
    ]
    lowered = line.lower()
    remote.extend(marker for marker in _REMOTE_DOMAIN_MARKERS if marker in lowered)
    return remote


def _offenders(paths: list[Path]) -> list[str]:
    """The guard's whole verdict, over an explicit population, so the population and the
    scan can be tested separately instead of only together on the real tree."""
    offenders: list[str] = []
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):  # pragma: no cover - binary-ish asset
            continue
        for number, line in enumerate(text.splitlines(), start=1):
            if _ALLOW_MARKER in line.lower():
                continue
            if line.strip() in _ALLOWED_REMOTE_LINES:
                continue
            if _remote_hosts_in(line):
                try:
                    shown = path.relative_to(_REPO_ROOT)
                except ValueError:
                    shown = path
                offenders.append(f"{shown}:{number}: {line.strip()[:120]}")
    return offenders


def test_the_population_has_not_shrunk(capsys: pytest.CaptureFixture[str]) -> None:
    """What was scanned, and how much of it. A silent exclusion is how a guard goes green
    by covering nothing."""
    files = _files()
    with capsys.disabled():
        print(
            f"\noffline guard: scanned {len(files)} shipped source files under "
            f"{len(_SCANNED_TREES)} trees (floor {POPULATION_FLOOR})"
        )
    assert len(files) >= POPULATION_FLOOR, (
        f"the guard now scans {len(files)} files, below its floor of {POPULATION_FLOOR}: a "
        "tree, a suffix or a file left the population. If that was deliberate, lower the "
        "floor in the same commit and say what left and why."
    )


def test_shipped_ui_sources_reference_no_remote_host() -> None:
    offenders = _offenders(_files())
    assert (
        not offenders
    ), "the shipped UI must not reference a remote host (offline-first, Wave 1 §1):\n" + "\n".join(
        offenders
    )


def test_next_config_pins_no_remote_image_host() -> None:
    config = (_REPO_ROOT / "apps" / "web" / "next.config.ts").read_text(encoding="utf-8")
    assert "remotePatterns" not in config
    assert "assetPrefix" not in config


def test_scanner_actually_sees_the_trees() -> None:
    """A guard that scans nothing would pass forever."""
    files = _files()
    assert len(files) > 50
    assert any(path.name == "page.tsx" for path in files)


@pytest.mark.parametrize("marker", ["https://cdn.example.com/x.js"])
def test_scanner_would_catch_a_remote_reference(tmp_path: Path, marker: str) -> None:
    probe = tmp_path / "probe.tsx"
    probe.write_text(f"const src = '{marker}';\n", encoding="utf-8")
    text = probe.read_text(encoding="utf-8").lower()
    assert any(candidate in text for candidate in _REMOTE_MARKERS)


@pytest.mark.parametrize(
    "origin",
    [
        "http://127.0.0.1:8000",
        "http://localhost:8000",
        "http://[::1]:8000",
        "ws://127.0.0.1:8000",
    ],
)
def test_a_loopback_origin_is_local_not_remote(origin: str) -> None:
    """The till talking to its own API is the whole point of offline-first."""
    assert _remote_hosts_in(f'const connectSrc = "{origin}";') == []


@pytest.mark.parametrize(
    "line",
    [
        "const api = 'https://api.pharmaos.example/v1';",
        'const socket = "wss://push.example.com/till";',
        "@import url('https://fonts.googleapis.com/css2?family=Cairo');",
        '<script src="//unpkg.com/x.js"></script>',
        "fetch('http://192.168.1.50:8000/api')",
    ],
)
def test_a_remote_origin_is_still_remote(line: str) -> None:
    """Loopback is the only exception: everything else is flagged, LAN included."""
    assert _remote_hosts_in(line)


def test_a_source_file_with_a_remote_host_is_reported(tmp_path: Path) -> None:
    """The walker and the scan together, on a tree small enough to know the answer."""
    src = tmp_path / "src" / "lib"
    src.mkdir(parents=True)
    (src / "bundle.ts").write_text(
        "const api = 'https://api.pharmaos.example/v1';\n", encoding="utf-8"
    )
    assert _offenders(_files((tmp_path / "src",)))


def test_a_test_file_is_not_in_the_population(tmp_path: Path) -> None:
    """A Vitest file beside its module never enters the bundle, so it is not the guard's
    business - and if that changes, this test is the one that says so."""
    lib = tmp_path / "src" / "lib"
    nested = tmp_path / "src" / "__tests__"
    lib.mkdir(parents=True)
    nested.mkdir(parents=True)
    (lib / "login-submit.test.ts").write_text(
        "const u = 'http://till.local:3100/login';\n", encoding="utf-8"
    )
    (lib / "other.spec.tsx").write_text(
        "const u = 'http://till.local:3100/login';\n", encoding="utf-8"
    )
    (nested / "helper.ts").write_text(
        "const u = 'http://till.local:3100/login';\n", encoding="utf-8"
    )
    (lib / "login-submit.ts").write_text(
        "export const base = 'http://127.0.0.1:8000';\n", encoding="utf-8"
    )
    assert [path.name for path in _files((tmp_path / "src",))] == ["login-submit.ts"]
