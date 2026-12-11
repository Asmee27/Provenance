import enum
import uuid
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, Enum, ForeignKey, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.mixins import TimestampMixin

if TYPE_CHECKING:
    from app.models.project import Project
    from app.models.user import User


class SubmissionStatus(str, enum.Enum):
    """Processing lifecycle status for a project verification submission."""

    PENDING = "PENDING"
    QUEUED = "QUEUED"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class Submission(TimestampMixin, Base):
    """Student submission linking a project to a GitHub repository snapshot."""

    __tablename__ = "submissions"
    __table_args__ = (
        CheckConstraint(
            "length(trim(repository_url)) > 0",
            name="repository_url_not_empty",
        ),
        CheckConstraint(
            "length(trim(branch)) > 0",
            name="branch_not_empty",
        ),
        CheckConstraint(
            "commit_sha IS NULL OR length(trim(commit_sha)) BETWEEN 7 AND 40",
            name="commit_sha_valid_length",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    submitted_by_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    repository_url: Mapped[str] = mapped_column(
        String(2048),
        nullable=False,
    )
    branch: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        default="main",
        server_default="main",
    )
    commit_sha: Mapped[str | None] = mapped_column(
        String(40),
        nullable=True,
    )
    status: Mapped[SubmissionStatus] = mapped_column(
        Enum(SubmissionStatus, name="submission_status"),
        nullable=False,
        default=SubmissionStatus.PENDING,
        server_default=SubmissionStatus.PENDING.value,
        index=True,
    )
    error_message: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    project: Mapped["Project"] = relationship(back_populates="submissions")
    submitted_by: Mapped["User"] = relationship(back_populates="submissions")

    def __repr__(self) -> str:
        return (
            f"<Submission id={self.id} project_id={self.project_id} "
            f"status={self.status.value}>"
        )
