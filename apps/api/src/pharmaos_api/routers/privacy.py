"""Subject rights endpoints (PDPL): erasure, access, consent, retention.

Permission tiers (packages/shared/src/permissions.ts):
  privacy.view       super_admin, branch_manager, pharmacist - read what we hold, and export it
  privacy.erase      super_admin, branch_manager             - anonymise a person
  privacy.consent    super_admin, branch_manager, pharmacist, cashier - record or withdraw consent
  privacy.retention  super_admin                              - run the sweep

Mutations enforce CSRF. The access export is the one route here that answers with a file
rather than the JSON envelope: a pharmacist hands it to a patient, so it leaves as CSV when
asked for CSV.
"""

import json
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.branch_access import request_scope
from pharmaos_api.db import get_session
from pharmaos_api.deps import get_current_user, require_permission
from pharmaos_api.errors import success_envelope
from pharmaos_api.models import User
from pharmaos_api.security.csrf import enforce_csrf
from pharmaos_api.services import privacy_service as svc

router = APIRouter(prefix="/api/v1", tags=["privacy"])

_view = Depends(require_permission("privacy.view"))
_erase = Depends(require_permission("privacy.erase"))
_consent = Depends(require_permission("privacy.consent"))
_retention = Depends(require_permission("privacy.retention"))


# THE CALLER'S BRANCHES, AS A DEPENDENCY. Every route in this file that addresses a person takes
# it, because a subject id is not a branch's row: `data_subjects` carries no branch, so the central
# guard cannot scope it and this file must (plan 4.4). None means unrestricted - the owner.
Scope = Annotated[frozenset[uuid.UUID] | None, Depends(request_scope)]


# ---------------------------------- models ----------------------------------


class ErasureIn(BaseModel):
    """The request as it reached the counter.

    `channel` is required because "he asked us" is not a record: a written request and a
    phone call are answered differently when the person comes back and says nobody told them.
    """

    channel: Literal["in_person", "phone", "written", "email", "app"]
    reference: str | None = Field(default=None, max_length=200)
    note: str | None = Field(default=None, max_length=1000)


class ErasureResultData(BaseModel):
    subject_id: str
    subject_token: str
    request_id: str
    event_id: str
    performed_at: str | None
    identifiers_scrubbed: dict[str, object]
    retained: list[dict[str, object]]
    legal_basis: str | None
    legal_question: str | None
    retention_until: str | None


class ErasureResultOut(BaseModel):
    success: Literal[True]
    data: ErasureResultData


class ErasureHistoryData(BaseModel):
    requests: list[dict[str, object]]
    events: list[dict[str, object]]


class ErasureHistoryOut(BaseModel):
    success: Literal[True]
    data: ErasureHistoryData


class ErasurePreviewData(BaseModel):
    """What the erasure will do, read before the button (plan 4.3).

    Deliberately the same shape the erasure event answers with: the fields that will be scrubbed
    and the classes that will be kept, with their basis and end date. The screen composes its
    sentence from these facts in the reader's language; the API carries no sentence of its own.
    """

    subject_token: str
    already_erased: bool
    anonymised_at: str | None
    will_scrub: list[dict[str, object]]
    will_keep: list[dict[str, object]]
    accounts_closed: int
    clinical_flags: dict[str, object]
    legal_basis: str | None
    legal_question: str | None
    retention_until: str | None
    as_of: str


class ErasurePreviewOut(BaseModel):
    success: Literal[True]
    data: ErasurePreviewData


class ConsentIn(BaseModel):
    purpose: Literal["processing", "marketing"]
    notice_code: str = Field(min_length=1, max_length=80)
    notice_version: int = Field(ge=1)
    granted_via: Literal["counter", "phone", "written", "app"]
    evidence_ref: str | None = Field(default=None, max_length=200)


class ConsentOut(BaseModel):
    success: Literal[True]
    data: dict[str, object]


class ConsentListOut(BaseModel):
    success: Literal[True]
    data: list[dict[str, object]]


class WithdrawIn(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


class NoticesOut(BaseModel):
    success: Literal[True]
    data: list[dict[str, object]]


class RetentionStatusOut(BaseModel):
    success: Literal[True]
    data: dict[str, object]


class RetentionRunOut(BaseModel):
    success: Literal[True]
    data: dict[str, object]


# ---------------------------------- routes ----------------------------------


@router.post("/subjects/{subject_id}/erasure", response_model=ErasureResultOut)
async def erase_subject(
    subject_id: uuid.UUID,
    body: ErasureIn,
    request: Request,
    scope: Scope,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _erase,
) -> dict[str, object]:
    """Anonymise one person and write the proof. One transaction: request, scrub, event.

    THE SCOPE IS PASSED TWICE ON PURPOSE. `get_subject` refuses a person outside the caller's
    branches, and `erase_subject` refuses them again on its own - the second check is what covers
    a future caller that reaches the service without going through this route.
    """
    enforce_csrf(request)
    subject = await svc.get_subject(session, subject_id, allowed_branch_ids=scope)
    result = await svc.erase_subject(
        session,
        actor=actor,
        subject=subject,
        channel=body.channel,
        reference=body.reference,
        note=body.note,
        allowed_branch_ids=scope,
    )
    return success_envelope(result)


@router.get("/subjects/{subject_id}/erasure", response_model=ErasureHistoryOut)
async def erasure_history(
    subject_id: uuid.UUID,
    scope: Scope,
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    subject = await svc.get_subject(session, subject_id, allowed_branch_ids=scope)
    return success_envelope(await svc.erasure_history(session, subject.id))


@router.get("/subjects/{subject_id}/erasure/preview", response_model=ErasurePreviewOut)
async def erasure_preview(
    subject_id: uuid.UUID,
    scope: Scope,
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    """What survives the erasure, BEFORE anybody presses the button.

    This is the route the screen reads to say the sentence out loud at the counter: these fields
    are cleared, these records are kept on this basis until this date, and the allergy warning
    stays as a warning with nobody's name on it. A refusal - an already-erased person, a person
    outside the caller's branches - is answered here exactly as the erasure would answer it, so the
    screen never promises an action the button will then fail to perform.
    """
    subject = await svc.get_subject(session, subject_id, allowed_branch_ids=scope)
    return success_envelope(
        await svc.erasure_preview(session, subject=subject, allowed_branch_ids=scope)
    )


@router.get("/subjects/{subject_id}/consents", response_model=ConsentListOut)
async def list_consents(
    subject_id: uuid.UUID,
    scope: Scope,
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    subject = await svc.get_subject(session, subject_id, allowed_branch_ids=scope)
    return success_envelope(await svc.list_consents(session, subject.id))


@router.post("/subjects/{subject_id}/consents", response_model=ConsentOut)
async def record_consent(
    subject_id: uuid.UUID,
    body: ConsentIn,
    request: Request,
    scope: Scope,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _consent,
) -> dict[str, object]:
    enforce_csrf(request)
    subject = await svc.get_subject(session, subject_id, allowed_branch_ids=scope)
    return success_envelope(
        await svc.record_consent(
            session,
            actor=actor,
            subject=subject,
            purpose=body.purpose,
            notice_code=body.notice_code,
            notice_version=body.notice_version,
            granted_via=body.granted_via,
            evidence_ref=body.evidence_ref,
        )
    )


@router.post("/subjects/{subject_id}/consents/{purpose}/withdraw", response_model=ConsentOut)
async def withdraw_consent(
    subject_id: uuid.UUID,
    purpose: Literal["processing", "marketing"],
    body: WithdrawIn,
    request: Request,
    scope: Scope,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _consent,
) -> dict[str, object]:
    enforce_csrf(request)
    subject = await svc.get_subject(session, subject_id, allowed_branch_ids=scope)
    return success_envelope(
        await svc.withdraw_consent(
            session, actor=actor, subject=subject, purpose=purpose, reason=body.reason
        )
    )


class AccessExportResponse(Response):
    """The access export as a document, not an envelope.

    A response class of its own because FastAPI documents the success body from
    `response_class`, and the default would publish `application/json` for a route that can
    answer a CSV file. The concrete media type is set on the instance per request (json or
    text/csv), which is why the class names the family rather than one of the two.
    """

    media_type = "application/octet-stream"


@router.get(
    "/subjects/{subject_id}/access-export",
    response_class=AccessExportResponse,
    response_model=None,
)
async def access_export(
    subject_id: uuid.UUID,
    scope: Scope,
    format: Literal["json", "csv"] = Query(default="json"),
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _view,
) -> Response:
    """Everything the pharmacy holds about one person, in one document.

    Not wrapped in the JSON envelope: this is the thing the pharmacist hands over, so it has
    to be readable as it comes. The export is recorded (who, when, how big, a hash) and
    audited; the document itself is never stored.
    """
    subject = await svc.get_subject(session, subject_id, allowed_branch_ids=scope)
    document = await svc.build_access_export(session, subject=subject)
    if format == "csv":
        payload = svc.export_as_csv(document).encode("utf-8-sig")
        media_type = "text/csv; charset=utf-8"
        filename = f"subject-{subject.subject_token}.csv"
    else:
        payload = json.dumps(document, ensure_ascii=False, indent=2, default=str).encode("utf-8")
        media_type = "application/json; charset=utf-8"
        filename = f"subject-{subject.subject_token}.json"
    await svc.record_export(
        session,
        actor=actor,
        subject=subject,
        document=document,
        export_format=format,
        payload=payload,
    )
    return Response(
        content=payload,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/privacy/notices", response_model=NoticesOut)
async def notices(
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    return success_envelope(await svc.notices(session))


@router.get("/privacy/retention", response_model=RetentionStatusOut)
async def retention_status(
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    return success_envelope(await svc.retention_status(session))


@router.post("/privacy/retention/run", response_model=RetentionRunOut)
async def run_retention(
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _retention,
) -> dict[str, object]:
    enforce_csrf(request)
    return success_envelope(await svc.run_retention_sweep(session, trigger="manual", actor=actor))
