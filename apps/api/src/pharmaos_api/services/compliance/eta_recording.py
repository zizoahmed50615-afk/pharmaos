"""Record one real ETA HTTP exchange, and replay it through the same transport seam.

Why this exists. The Invalid verdict path is proved by a stub that returns a hand-built verdict
object, so the code that reads the authority's ANSWER - `_verdict_from_details` - has never seen
the authority's JSON. A stub can only ever agree with itself. This module closes that gap without
pretending to have closed it: `Recorder` wraps the real transport and writes what went out and what
came back, verbatim, and `replay_transport` feeds those bytes back through `HttpEtaAdapter` so the
parsing, the error mapping and the reason extraction all run on real input.

The simulator keeps refusing to invent an Invalid verdict, and it should: a double that fabricates
the authority's judgment fabricates the very state the record exists to prove. So the capture is
the only honest source of an Invalid, and it needs credentials only the pharmacy's owner can
obtain. This module makes that a command rather than a project.

REDACTION IS NOT OPTIONAL. A bearer token in a stored file is a credential in a repository. The
redaction itself lives in services/financial_redaction.py, which owns the one copy of that rule:
this module imports it rather than keeping its own list of credential names, because the day
someone adds a name to the rule a copy here would keep leaking it.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pharmaos_api.services.financial_redaction import (
    redact_credential_body,
    redact_credential_headers,
)

#: What a recording must say about itself. "captured" means a real exchange against the authority;
#: "documented-shape" means it was written from the published documentation and proves only that
#: the parser reads that shape. The distinction is the point: a test that says "proved against a
#: real recorded response" must be reading a file that says "captured".
SOURCES = ("captured", "documented-shape")

Transport = Callable[[str, str, dict[str, str], "bytes | None"], "tuple[int, dict[str, str], str]"]


@dataclass
class Recorder:
    """Wraps a real transport, records every exchange, and answers exactly as it did."""

    inner: Transport
    exchanges: list[dict[str, Any]] = field(default_factory=list)

    def __call__(
        self, method: str, url: str, headers: dict[str, str], body: bytes | None
    ) -> tuple[int, dict[str, str], str]:
        status, response_headers, text = self.inner(method, url, headers, body)
        self.exchanges.append(
            {
                "method": method,
                "url": url,
                "request_headers": redact_credential_headers(headers),
                "request_body": body.decode("utf-8") if body else None,
                "status": status,
                "response_headers": response_headers,
                "response_body": redact_credential_body(text),
            }
        )
        return status, response_headers, text

    def dump(self, path: str | Path, *, source: str, note: str = "") -> Path:
        if source not in SOURCES:
            raise ValueError(f"a recording must say what it is: one of {SOURCES}")
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(
                {"source": source, "note": note, "exchanges": self.exchanges},
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        return target


def load_recording(path: str | Path) -> dict[str, Any]:
    """Read a recording, refusing one that does not say where it came from."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("source") not in SOURCES:
        raise ValueError(
            f"{path} does not say what it is: a recording must carry source one of {SOURCES}. "
            "An unlabelled file is the one that gets quoted as real."
        )
    exchanges = data.get("exchanges")
    if not isinstance(exchanges, list) or not exchanges:
        raise ValueError(f"{path} has no exchanges in it")
    return data


def replay_transport(recording: dict[str, Any]) -> Transport:
    """Answer from a recording, in order, and fail loudly when the recording runs out.

    The URL is checked against the recorded one: a replay that answers the wrong endpoint with
    the right bytes would pass a test about nothing.
    """
    queue = list(recording["exchanges"])

    def transport(
        method: str, url: str, headers: dict[str, str], body: bytes | None
    ) -> tuple[int, dict[str, str], str]:
        if not queue:
            raise AssertionError(f"the recording has no answer left for {method} {url}")
        exchange = queue.pop(0)
        if exchange["method"] != method or exchange["url"] != url:
            raise AssertionError(
                "the recording answered a different exchange than the one asked for: "
                f"asked {method} {url}, recorded {exchange['method']} {exchange['url']}"
            )
        return (
            int(exchange["status"]),
            dict(exchange["response_headers"]),
            exchange["response_body"],
        )

    return transport
