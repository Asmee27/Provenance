import uuid
from collections.abc import Generator

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.models import Base, Project, Submission, SubmissionStatus, User, UserRole


@pytest.fixture
def db_session() -> Generator[Session, None, None]:
    """Provide an isolated in-memory SQLite session with foreign keys enabled."""
    test_engine = create_engine("sqlite:///:memory:")

    @event.listens_for(test_engine, "connect")
    def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=test_engine)
    TestingSessionLocal = sessionmaker(
        bind=test_engine,
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
    )

    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=test_engine)
        test_engine.dispose()


def test_create_users_for_all_roles(db_session: Session) -> None:
    student = User(
        email="student@university.edu",
        full_name="Ada Lovelace",
        role=UserRole.STUDENT,
    )
    professor = User(
        email="prof@university.edu",
        full_name="Grace Hopper",
        role=UserRole.PROFESSOR,
    )
    admin = User(
        email="admin@university.edu",
        full_name="Alan Turing",
        role=UserRole.ADMIN,
    )

    db_session.add_all([student, professor, admin])
    db_session.commit()

    assert isinstance(student.id, uuid.UUID)
    assert student.is_active is True
    assert student.created_at is not None
    assert student.updated_at is not None
    assert {u.role for u in (student, professor, admin)} == {
        UserRole.STUDENT,
        UserRole.PROFESSOR,
        UserRole.ADMIN,
    }


def test_project_and_submission_relationships(db_session: Session) -> None:
    student = User(
        email="dev@university.edu",
        full_name="Linus Student",
        role=UserRole.STUDENT,
    )
    db_session.add(student)
    db_session.flush()

    project = Project(
        owner_id=student.id,
        title="FastAPI Auth Service",
        description="JWT-based authentication service",
        course_code="CS401",
        academic_term="Fall 2026",
    )
    db_session.add(project)
    db_session.flush()

    submission = Submission(
        project_id=project.id,
        submitted_by_id=student.id,
        repository_url="https://github.com/example/fastapi-auth",
        branch="main",
        commit_sha="a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2",
        status=SubmissionStatus.PENDING,
    )
    db_session.add(submission)
    db_session.commit()
    db_session.refresh(student)
    db_session.refresh(project)
    db_session.refresh(submission)

    assert submission.project is project
    assert submission.submitted_by is student
    assert project.owner is student
    assert project.submissions == [submission]
    assert student.projects == [project]
    assert student.submissions == [submission]
    assert submission.branch == "main"
    assert submission.status == SubmissionStatus.PENDING


def test_user_email_unique_constraint(db_session: Session) -> None:
    user1 = User(email="dup@university.edu", full_name="First User")
    user2 = User(email="dup@university.edu", full_name="Second User")

    db_session.add(user1)
    db_session.commit()

    db_session.add(user2)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_submission_check_and_foreign_key_constraints(db_session: Session) -> None:
    student = User(email="checks@university.edu", full_name="Check User")
    db_session.add(student)
    db_session.flush()

    project = Project(owner_id=student.id, title="Constraint Project")
    db_session.add(project)
    db_session.commit()

    bad_url = Submission(
        project_id=project.id,
        submitted_by_id=student.id,
        repository_url="   ",
        branch="main",
    )
    db_session.add(bad_url)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    bad_sha = Submission(
        project_id=project.id,
        submitted_by_id=student.id,
        repository_url="https://github.com/example/repo",
        branch="main",
        commit_sha="short",
    )
    db_session.add(bad_sha)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    missing_project = Submission(
        project_id=uuid.uuid4(),
        submitted_by_id=student.id,
        repository_url="https://github.com/example/repo",
        branch="main",
    )
    db_session.add(missing_project)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_cascade_delete_from_project_and_user(db_session: Session) -> None:
    student = User(email="cascade@university.edu", full_name="Cascade User")
    db_session.add(student)
    db_session.flush()

    project = Project(owner_id=student.id, title="Cascade Project")
    db_session.add(project)
    db_session.flush()

    submission = Submission(
        project_id=project.id,
        submitted_by_id=student.id,
        repository_url="https://github.com/example/cascade",
        branch="develop",
    )
    db_session.add(submission)
    db_session.commit()

    db_session.delete(student)
    db_session.commit()

    assert db_session.query(User).count() == 0
    assert db_session.query(Project).count() == 0
    assert db_session.query(Submission).count() == 0
