from datetime import datetime

from sqlalchemy import Boolean, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base
from app.models.mixins import TimestampMixin
from app.models.types import UTCDateTime


class UserNotification(TimestampMixin, Base):
    __tablename__ = "user_notifications"
    __table_args__ = (
        Index("ix_user_notifications_user_read_created", "user_id", "is_read", "created_at"),
        Index("ix_user_notifications_user_id_id", "user_id", "id"),
        Index("ix_user_notifications_user_read_id", "user_id", "is_read", "id"),
        Index("ix_user_notifications_project_id", "project_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    notification_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    read_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    # Optional references (nullable)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id", ondelete="SET NULL"), nullable=True)
    project_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    actor_display_name: Mapped[str | None] = mapped_column(String(255), nullable=True)

    user = relationship("User", back_populates="notifications")

    @property
    def notification_type_label(self) -> str:
        return self.notification_type
