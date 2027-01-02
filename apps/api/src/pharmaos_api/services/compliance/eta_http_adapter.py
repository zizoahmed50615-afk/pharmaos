"""Real ETA e-receipt HTTP adapter: the transport behind the port in eta_adapter.py.

The port builds the document (`eta_adapter.build_receipt`) and the outbox stores it as the text
whose hash is the receipt's uuid. This module only does what needs the network: it turns that
document into a submission body, sends it, and asks the authority what it decided.

Everything here follows the Egyptian Tax Authority's own published SDK:
  https://sdk.invoicing.eta.gov.eg/ereceiptapi/01-authenticate-pos/   (client credentials + POS
  headers)
  https://sdk.invoicing.eta.gov.eg/ereceiptapi/02-submit-receipt/     (POST, 202, accepted/rejected)
  https://sdk.invoicing.eta.gov.eg/ereceiptapi/03-get-receipt-details/(the verdict)
  https://sdk.invoicing.eta.gov.eg/apigovernance/                     (429/503 and Retry-After)

Three behaviours worth knowing before reading the code.

1. NO SIGNATURE IS FABRICATED. The documented contract wants a CAdES-BES issuer signature, but
   ETA states in three places that signature validation is not deployed yet, the Integration
   Toolkit says signing is disabled, and ETA's own Postman collection submits no `signatures`
   element. So the body carries none today. `sign()` is still the right seam: a real signature
   goes here and nowhere else when a pharmacy has an eSeal certificate.

2. THE UUID IS OURS, AND IT IS THE IDEMPOTENCY KEY. ETA requires the taxpayer to compute it from
   the receipt, and the outbox does, at issue. Because it is deterministic, every submission is
   preceded by a lookup of that uuid: a retry after an unknown outcome finds the receipt instead
   of issuing a second one. That is the only safe way to retry the dangerous case.

3. AN UNKNOWN OUTCOME IS ITS OWN ERROR. A timeout or a 5xx may mean the document landed. It
   raises EtaUnknownOutcomeError so the outbox records a distinct state, and the next attempt's
   lookup resolves it.

No module-level state beyond the token cache, and no import of the application, so this can be
tested on its own with a fake transport.
"""

from __future__ import annotations

import datetime as dt
import json
import threading
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from pharmaos_api.services.compliance.eta_adapter import (
    EtaAdapterError,
    EtaReceiptVerdict,
    EtaRejectedError,
    EtaRetryableError,
    EtaSubmissionResult,
    EtaUnknownOutcomeError,
)
from pharmaos_api.services.compliance.eta_canonical import (
    dumps_document,
    load_json,
    qr_content,
)

UTC = dt.UTC

#: Settings the adapter reads off the application settings object. Every one of them is issued to
#: the pharmacy as taxpayer, not to the vendor, which is why they are per-device configuration
#: rather than anything the product ships with.
REQUIRED_SETTINGS = (
    "eta_identity_url",
    "eta_api_url",
    "eta_portal_url",
    "eta_client_id",
    "eta_pos_serial",
    "eta_pos_os_version",
    "eta_pos_model_framework",
)

#: The two secrets, and the keystore entry each one lives in. They are NOT settings fields: this
#: repo's secrets policy keeps .env to non-secret configuration and reads secrets from the OS
#: keystore (see config.py's header). The client secret is issued by ETA to the pharmacy's
#: taxpayer account; the pre-shared key is issued with the POS registration. Both belong to the
#: pharmacy, not to the product, so neither is ever shipped or committed.
REQUIRED_KEYSTORE_ENTRIES = {
    "eta_client_secret": "ETA_CLIENT_SECRET",
    "eta_pre_shared_key": "ETA_PRESHARED_KEY",
}


class EtaConfigError(EtaAdapterError):
    """A required setting is missing. Names every missing one at once, not one per attempt."""


@dataclass(frozen=True)
class EtaCredentials:
    identity_url: str
    api_url: str
    portal_url: str
    client_id: str
    client_secret: str
    pos_serial: str
    pos_os_version: str
    pos_model_framework: str
    pre_shared_key: str
    timeout_seconds: float = 30.0


def credentials_from_settings(settings: object, *, read_secret=None) -> EtaCredentials:
    """Build credentials from settings plus the keystore, naming everything missing at once.

    `read_secret` is injectable so tests never touch the OS keystore. In the application it is
    `keystore.get_secret`, imported here because the keystore imports config.
    """
    if read_secret is None:
        from pharmaos_api.security import keystore  # local: keystore imports config

        read_secret = keystore.get_secret

    def get(name: str) -> str | None:
        value = getattr(settings, name, None)
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    missing = [name for name in REQUIRED_SETTINGS if get(name) is None]
    secrets: dict[str, str] = {}
    for field, entry in REQUIRED_KEYSTORE_ENTRIES.items():
        value = read_secret(entry)
        text = str(value).strip() if value is not None else ""
        if text:
            secrets[field] = text
        else:
            missing.append(f"{entry} (OS keystore)")
    if missing:
        raise EtaConfigError(
            "ETA e-receipt credentials are not configured; missing: " + ", ".join(sorted(missing))
        )
    return EtaCredentials(
        identity_url=get("eta_identity_url").rstrip("/"),
        api_url=get("eta_api_url").rstrip("/"),
        portal_url=get("eta_portal_url").rstrip("/"),
        client_id=get("eta_client_id"),
        client_secret=secrets["eta_client_secret"],
        pos_serial=get("eta_pos_serial"),
        pos_os_version=get("eta_pos_os_version"),
        pos_model_framework=get("eta_pos_model_framework"),
        pre_shared_key=secrets["eta_pre_shared_key"],
        timeout_seconds=float(get("eta_timeout_seconds") or 30.0),
    )


class _TokenCache:
    """Access tokens live one hour; refresh a minute early. Process-wide, thread-safe."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._tokens: dict[tuple[str, str], tuple[str, dt.datetime]] = {}

    def get(self, key: tuple[str, str]) -> str | None:
        with self._lock:
            found = self._tokens.get(key)
        if found is None:
            return None
        token, expires_at = found
        if dt.datetime.now(UTC) >= expires_at:
            return None
        return token

    def put(self, key: tuple[str, str], token: str, expires_in: int) -> None:
        expiry = dt.datetime.now(UTC) + dt.timedelta(seconds=max(expires_in - 60, 30))
        with self._lock:
            self._tokens[key] = (token, expiry)

    def drop(self, key: tuple[str, str]) -> None:
        with self._lock:
            self._tokens.pop(key, None)


_TOKENS = _TokenCache()


class HttpEtaAdapter:
    """Submits e-receipt documents to the Egyptian Tax Authority and asks for the verdict."""

    is_simulator = False

    def __init__(self, credentials: EtaCredentials, *, transport=None) -> None:
        self._creds = credentials
        self._transport = transport or _urllib_transport(credentials.timeout_seconds)

    # -- port: sign ---------------------------------------------------------

    def sign(self, document: dict[str, object]) -> str:
        """The submission body for one document.

        The document is already the receipt ETA expects, with its uuid and its chain position
        filled in at issue. Wrapping it is the whole job: `dumps_document` keeps decimal text
        exactly, because the body's numbers are the numbers the uuid was hashed from.
        """
        if not isinstance(document, dict) or "header" not in document:
            # A row whose stored document is missing reaches here with the internal payload. Name
            # that exactly: it is an outbox fault to fix, not a network problem to retry.
            kind = str(document.get("document_type") or "") if isinstance(document, dict) else ""
            if kind:
                raise EtaAdapterError(
                    f"this row carries the internal {kind} payload, not an ETA document: the "
                    "outbox must build the document (with its uuid and its reference) before it "
                    "can be signed, so nothing was sent"
                )
            raise EtaAdapterError(
                "sign() needs the receipt document the outbox built, not a payload"
            )
        return dumps_document({"receipts": [document]})

    # -- port: submit -------------------------------------------------------

    def submit(self, *, signed_payload: str, payload: dict[str, object]) -> EtaSubmissionResult:
        body = load_json(signed_payload)
        try:
            document = body["receipts"][0]
            eta_uuid = str(document["header"]["uuid"])
            receipt_number = str(document["header"]["receiptNumber"])
        except (KeyError, IndexError, TypeError) as exc:
            raise EtaAdapterError("the signed payload is not a receipt submission body") from exc

        # Free idempotency check: the uuid is deterministic, so a retry finds its own receipt.
        if self._lookup(eta_uuid) is not None:
            return self._result(document, accepted=True)

        token = self._token()
        status, headers, text = self._send(
            "POST",
            self._creds.api_url + "/api/v1/receiptsubmissions",
            {
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Accept-Language": "ar",
                "Authorization": "Bearer " + token,
            },
            signed_payload.encode("utf-8"),
        )

        if status == 202:
            return self._interpret_accepted(document, receipt_number, text)
        if status == 422:
            # Identical payload within the last 10 minutes: it landed.
            return self._result(document, accepted=True)
        if status == 401:
            _TOKENS.drop(self._token_key())
            raise EtaRetryableError("ETA rejected the access token; retry with a fresh one")
        if status in (429, 503):
            raise EtaRetryableError(
                f"ETA throttled the submission (HTTP {status})",
                retry_after=_retry_after(headers),
            )
        if 400 <= status < 500:
            raise EtaRejectedError(
                f"ETA rejected the document (HTTP {status}): {_error_text(text)}"
            )

        raise EtaUnknownOutcomeError(
            "ETA submission outcome is unknown "
            f"(HTTP {status}); receipt {eta_uuid} must be reconciled by lookup, not resubmitted"
        )

    # -- port: fetch_receipt ------------------------------------------------

    def fetch_receipt(self, *, eta_uuid: str) -> EtaReceiptVerdict:
        """Get Receipt Details: what the authority decided about a submitted receipt.

        The only thing that may turn an accepted submission into a verdict. A 202 is not a
        judgement, and a 404 is not a verdict either: it means the question cannot be answered
        yet, so it raises retryable and the row stays accepted rather than being marked invalid
        on a lookup miss.
        """
        token = self._token()
        status, headers, text = self._send(
            "GET",
            f"{self._creds.api_url}/api/v1/receipts/{eta_uuid}/details",
            {
                "Accept": "application/json",
                "Accept-Language": "ar",
                "Authorization": "Bearer " + token,
            },
            None,
        )
        if status == 200:
            return _verdict_from_details(load_json(text))
        if status == 404:
            raise EtaRetryableError(
                f"ETA has no receipt {eta_uuid} yet; the submission may still be processing"
            )
        if status == 401:
            _TOKENS.drop(self._token_key())
            raise EtaRetryableError("ETA rejected the access token while asking for a verdict")
        if status in (429, 503):
            raise EtaRetryableError(
                f"ETA throttled the verdict request (HTTP {status})",
                retry_after=_retry_after(headers),
            )
        if 400 <= status < 500:
            raise EtaAdapterError(
                f"ETA refused the verdict request (HTTP {status}): {_error_text(text)}"
            )
        raise EtaRetryableError(f"could not ask ETA for a verdict (HTTP {status})")

    # -- HTTP ---------------------------------------------------------------

    def _token_key(self) -> tuple[str, str]:
        return (self._creds.identity_url, self._creds.client_id)

    def _token(self) -> str:
        cached = _TOKENS.get(self._token_key())
        if cached:
            return cached
        body = urllib.parse.urlencode(
            {
                "grant_type": "client_credentials",
                "client_id": self._creds.client_id,
                "client_secret": self._creds.client_secret,
            }
        ).encode("utf-8")
        status, _headers, text = self._send(
            "POST",
            self._creds.identity_url + "/connect/token",
            {
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
                # The four POS headers are part of the credential set, not decoration: a wrong
                # serial or pre-shared key fails even when the client id and secret are right.
                "posserial": self._creds.pos_serial,
                "pososversion": self._creds.pos_os_version,
                "posmodelframework": self._creds.pos_model_framework,
                "presharedkey": self._creds.pre_shared_key,
            },
            body,
        )
        if status in (429, 503) or status >= 500:
            # The credential set was not judged at all: the identity service is busy or broken.
            # Calling that a configuration fault would send an operator to re-enter a secret that
            # is fine, so it is retryable instead.
            raise EtaRetryableError(
                f"ETA identity service is unavailable (HTTP {status}); the credentials were not "
                f"judged: {_error_text(text)}",
                retry_after=_retry_after(_headers),
            )
        if status != 200:
            # A 4xx here means ETA read the client id / secret / POS headers and refused them. The
            # usual cause is a pre-shared key or serial that does not match the one ETA issued.
            raise EtaConfigError(
                f"ETA identity service refused the POS credentials (HTTP {status}): "
                f"{_error_text(text)}"
            )
        parsed = load_json(text)
        token = parsed.get("access_token")
        if not token:
            raise EtaConfigError("ETA identity service returned no access_token")
        _TOKENS.put(self._token_key(), str(token), int(parsed.get("expires_in") or 3600))
        return str(token)

    def _lookup(self, eta_uuid: str) -> dict[str, object] | None:
        """Does ETA already hold this receipt? 200 yes, 404 no.

        If the question cannot be answered, the submission is not attempted: sending blind risks a
        second receipt for the same sale.
        """
        token = self._token()
        status, _headers, text = self._send(
            "GET",
            f"{self._creds.api_url}/api/v1/receipts/{eta_uuid}/details",
            {"Accept": "application/json", "Authorization": "Bearer " + token},
            None,
        )
        if status == 200:
            return load_json(text)
        if status == 404:
            return None
        if status == 401:
            _TOKENS.drop(self._token_key())
            raise EtaRetryableError("ETA rejected the access token during the receipt lookup")
        raise EtaRetryableError(
            f"could not confirm whether receipt {eta_uuid} exists (HTTP {status})"
        )

    def _send(
        self, method: str, url: str, headers: dict[str, str], body: bytes | None
    ) -> tuple[int, dict[str, str], str]:
        try:
            return self._transport(method, url, headers, body)
        except TimeoutError as exc:
            raise EtaUnknownOutcomeError(f"timed out talking to ETA: {exc}") from exc
        except OSError as exc:  # connection reset, DNS, TLS
            raise EtaRetryableError(f"network failure talking to ETA: {exc}") from exc

    def _interpret_accepted(
        self, document: dict[str, object], receipt_number: str, text: str
    ) -> EtaSubmissionResult:
        body = load_json(text) if text else {}
        for rejected in body.get("rejectedDocuments") or []:
            if str(rejected.get("receiptNumber")) == receipt_number:
                error = rejected.get("error") or {}
                raise EtaRejectedError(
                    "ETA rejected the receipt: "
                    + str(error.get("message") or "no message")
                    + (
                        f" (property {error.get('propertyPath')})"
                        if error.get("propertyPath")
                        else ""
                    )
                )
        for item in body.get("acceptedDocuments") or []:
            if str(item.get("receiptNumber")) == receipt_number:
                return self._result(document, accepted=True)
        raise EtaUnknownOutcomeError(
            f"ETA answered 202 but listed receipt {receipt_number} as neither accepted nor "
            f"rejected "
            f"(submission {body.get('submissionUUID')}); reconcile by lookup"
        )

    def _result(self, document: dict[str, object], *, accepted: bool) -> EtaSubmissionResult:
        header = document["header"]
        eta_uuid = str(header["uuid"])
        return EtaSubmissionResult(
            eta_uuid=eta_uuid,
            qr_data=qr_content(
                uuid=eta_uuid,
                date_time_issued_utc=str(header["dateTimeIssued"]),
                total=str(document["totalAmount"]),
                rin=str((document["seller"] or {})["rin"]),
                portal_base_url=self._creds.portal_url,
            ),
            accepted=accepted,
        )


def _verdict_from_details(body: object) -> EtaReceiptVerdict:
    """Read Get Receipt Details into the port's verdict.

    The authority's status is the only thing that decides. statusReason, per-field errors and the
    history are collected as reasons, because "invalid" on its own tells a pharmacist nothing they
    can act on.
    """
    if not isinstance(body, dict):
        raise EtaAdapterError("Get Receipt Details returned something that is not an object")
    receipt = body.get("receipt")
    receipt = receipt if isinstance(receipt, dict) else {}
    status = str(receipt.get("status") or body.get("status") or "").strip()
    if not status:
        raise EtaAdapterError(
            "Get Receipt Details returned no status; without the authority's word there is no "
            "verdict"
        )

    reasons: list[str] = []

    def add(value: object) -> None:
        text = str(value or "").strip()
        if text and text not in reasons and len(reasons) < 10:
            reasons.append(text)

    add(receipt.get("statusReason"))
    for key in ("errors", "errorDetails"):
        entries = receipt.get(key)
        if isinstance(entries, list):
            for entry in entries:
                if isinstance(entry, dict):
                    message = entry.get("message") or entry.get("error")
                    path = entry.get("propertyPath")
                    add(f"{message} ({path})" if message and path else (message or path))
                else:
                    add(entry)
    history = receipt.get("history")
    if isinstance(history, list):
        for entry in history[-3:]:
            if isinstance(entry, dict):
                add(entry.get("reason"))

    return EtaReceiptVerdict(status=status, reasons=tuple(reasons), simulated=False)


def _retry_after(headers: dict[str, str]) -> int | None:
    for key, value in (headers or {}).items():
        if key.lower() == "retry-after":
            try:
                return int(str(value).strip())
            except ValueError:
                return None
    return None


def _error_text(text: str) -> str:
    if not text:
        return "no response body"
    try:
        parsed = load_json(text)
    except ValueError:
        return text[:500]
    error = parsed.get("error") if isinstance(parsed, dict) else None
    if isinstance(error, dict):
        return str(error.get("message") or error.get("code") or error)
    if isinstance(error, str):
        return error
    return json.dumps(parsed, ensure_ascii=False)[:500]


def _urllib_transport(timeout: float):
    def transport(
        method: str, url: str, headers: dict[str, str], body: bytes | None
    ) -> tuple[int, dict[str, str], str]:
        # The scheme is checked here, not left to urlopen: this transport is given a URL by the
        # ETA configuration, and `file:` or a custom scheme must never reach urlopen.
        if urllib.parse.urlsplit(url).scheme not in ("http", "https"):
            raise ValueError(f"ETA transport refuses a non-http(s) URL scheme: {url!r}")
        request = urllib.request.Request(  # noqa: S310 - scheme allowlist above
            url, data=body, headers=headers, method=method
        )
        try:
            with urllib.request.urlopen(  # noqa: S310 - scheme allowlist above
                request, timeout=timeout
            ) as response:
                return response.status, dict(response.headers), response.read().decode("utf-8")
        except urllib.error.HTTPError as error:  # 4xx/5xx still carry a body
            return error.code, dict(error.headers or {}), error.read().decode("utf-8", "replace")

    return transport
