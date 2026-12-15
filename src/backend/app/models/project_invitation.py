from datetime import UTC, datetime, timedelta

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.config import settings
from app.models.base import Base
from app.models.mixins import TimestampMixin, utcnow
from app.models.types import UTCDateTime


def _default_invitation_expires_at() -> datetime:
    return utcnow() + timedelta(days=settings.invitation_ttl_days)


class ProjectInvitation(TimestampMixin, Base):
    __tablename__ = "project_invitations"
    __table_args__ = (
        UniqueConstraint("project_id", "email", name="uq_project_invitation_email"),
        CheckConstraint(
            "role IN ('owner', 'admin', 'editor', 'reviewer', 'viewer')",
            name="ck_project_invitations_role",
        ),
        Index("ix_project_invitations_project_status", "project_id", "status"),
        Index("ix_project_invitations_email_status", "email", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="pending", index=True)
    invite_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    invited_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    accepted_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        default=_default_invitation_expires_at,
        nullable=False,
    )

    project = relationship("Project", back_populates="invitations")
    invited_by = relationship("User", back_populates="sent_project_invitations")

    @property
    def is_expired(self) -> bool:
        if self.expires_at is None:
            return False
        expires_at_utc = (
            self.expires_at.replace(tzinfo=UTC)
            if self.expires_at.tzinfo is None
            else self.expires_at.astimezone(UTC)
        )
        return expires_at_utc <= utcnow()

    @property
    def project_name(self) -> str | None:
        return self.project.name if self.project is not None else None

    @property
    def invited_by_display_name(self) -> str | None:
        return self.invited_by.display_name if self.invited_by is not None else None
