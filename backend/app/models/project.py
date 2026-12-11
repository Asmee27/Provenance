import uuid
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, ForeignKey, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.mixins import TimestampMixin

if TYPE_CHECKING:
    from app.models.submission import Submission
    from app.models.user import User


class Project(TimestampMixin, Base):
    """Academic software project registered for verification."""

    __tablename__ = "projects"
    __table_args__ = (
        CheckConstraint("length(trim(title)) > 0", name="title_not_empty"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    owner_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )
    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )
    course_code: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        index=True,
    )
    academic_term: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )

    owner: Mapped["User"] = relationship(back_populates="projects")
    submissions: Mapped[list["Submission"]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="Submission.created_at.desc()",
    )

    def __repr__(self) -> str:
        return f"<Project id={self.id} title={self.title!r} owner_id={self.owner_id}>"
