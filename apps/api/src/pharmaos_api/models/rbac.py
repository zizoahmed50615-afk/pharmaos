"""roles / permissions / role_permissions table mirrors.

The permission MATRIX source of truth is packages/shared/permissions.ts,
seeded into these tables on every migration run (code always wins).
"""

import uuid

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, String, Text, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from pharmaos_api.models.base import Base, MandatoryColumnsMixin


class Role(MandatoryColumnsMixin, Base):
    __tablename__ = "roles"

    code: Mapped[str] = mapped_column(String(50), nullable=False, unique=True)
    name_ar: Mapped[str] = mapped_column(String(80), nullable=False)
    is_system: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("FALSE"))


class Permission(MandatoryColumnsMixin, Base):
    __tablename__ = "permissions"

    code: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)


class RolePermission(MandatoryColumnsMixin, Base):
    __tablename__ = "role_permissions"

    role_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("roles.id"), nullable=False
    )
    permission_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("permissions.id"), nullable=False
    )


class UserPermissionGrant(MandatoryColumnsMixin, Base):
    """A permission granted to one user on top of their role.

    The row is never deleted: revocation sets `revoked_at` and `revoked_by`, because a
    permission that was taken away is part of the record and an absence cannot be listed.
    `reason` is mandatory at the database level too - a widening of authority that cannot say
    why it exists is a widening nobody can defend in an audit.
    """

    __tablename__ = "user_permission_grants"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    permission_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("permissions.id"), nullable=False
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    #: NULL means no expiry, which is a different fact from expired.
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
