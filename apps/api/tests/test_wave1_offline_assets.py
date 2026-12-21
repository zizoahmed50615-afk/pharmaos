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


def _files() -> list[Path]:
    found: list[Path] = []
    for tree in _SCANNED_TREES:
        if not tree.is_dir():
            continue
        found.extend(
            path for path in tree.rglob("*") if path.is_file() and path.suffix in _SUFFIXES
        )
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


def test_shipped_ui_sources_reference_no_remote_host() -> None:
    offenders: list[str] = []
    for path in _files():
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
                offenders.append(f"{path.relative_to(_REPO_ROOT)}:{number}: {line.strip()[:120]}")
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
