"""Explicit shares for meeting records and durable captures."""

from sqlalchemy import CheckConstraint, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from baraza.db.base import Base


class MeetingAccessRow(Base):
    __tablename__ = "meeting_access"
    __table_args__ = (CheckConstraint("permission in ('read', 'edit')", name="permission"),)

    meeting_id: Mapped[str] = mapped_column(String(200), primary_key=True)
    source: Mapped[str] = mapped_column(String(16), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    permission: Mapped[str] = mapped_column(String(4))
