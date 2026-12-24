"""users table mirror."""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    SmallInteger,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from pharmaos_api.models.base import Base, MandatoryColumnsMixin
from pharmaos_api.models.rbac import Role


class User(MandatoryColumnsMixin, Base):
    __tablename__ = "users"

    username: Mapped[str] = mapped_column(String(50), nullable=False, unique=True)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    phone_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    token_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    #: Mobile-only counter (plan §5.4): a web logout bumps token_version, which
    #: must not cut the pharmacy's phones; mobile tokens compare this instead.
    mobile_token_version: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    failed_login_attempts: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default=text("0")
    )
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("TRUE"))
    #: The account's lifecycle state (20261222100000). is_active and this column answer two
    #: different questions - is_active is the switch an administrator flips, account_status is
    #: why - and authorization reads both: 'suspended' with is_active TRUE is still refused.
    account_status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'active'")
    )
    status_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: TRUE while the account holds a password somebody else chose. Until it is replaced the
    #: account may only read /auth/me, change it, or sign out (deps.get_current_user).
    password_change_required: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    # THERE IS NO access_version COLUMN HERE, and its absence is deliberate (20261224000100).
    # It was added as "an access version for batch concurrency" - bump it on every access
    # change and refuse a permission batch edited against a stale read - and no code ever
    # read, bumped or compared it. A column whose comment promises a guard is worse than no
    # column: the employment migration came to cite it as the thing that revokes a session,
    # which it never was. Session invalidation is token_version below (bumped by a role
    # change, a deactivation, a password change); a permission change needs no invalidation
    # because nothing about permissions lives in the token - deps.request_permission_codes
    # resolves them from the rows on every request.
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    role_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("roles.id"), nullable=True
    )

    role: Mapped[Role | None] = relationship(Role, foreign_keys=[role_id], lazy="joined")


class UserBranch(MandatoryColumnsMixin, Base):
    """F-001: explicit user -> branch membership (non-super_admin users only reach
    branches they belong to; see pharmaos_api.branch_access)."""

    __tablename__ = "user_branches"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )


class UserTotp(Base):
    """F-08c: the owner account's TOTP secret (encrypted) and replay guard."""

    __tablename__ = "user_totp"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), primary_key=True
    )
    secret_encrypted: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_used_step: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )


class UserRecoveryCode(Base):
    """F-08c: single-use recovery codes, stored as argon2id hashes."""

    __tablename__ = "user_recovery_codes"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    code_hash: Mapped[str] = mapped_column(Text, nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
