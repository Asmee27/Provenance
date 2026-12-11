from pathlib import Path

from app.services.ast_analyzer import PythonASTAnalyzer
from app.services.github_service import RepositorySnapshot

SAMPLE_SHA = "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2"


def _make_snapshot(workspace: Path, file_count: int, py_count: int) -> RepositorySnapshot:
    return RepositorySnapshot(
        repository_url="https://github.com/student/fastapi-demo",
        owner="student",
        name="fastapi-demo",
        full_name="student/fastapi-demo",
        branch="main",
        default_branch="main",
        commit_sha=SAMPLE_SHA,
        description="Synthetic test repository",
        primary_language="Python",
        reported_size_kb=20,
        archive_size_bytes=4096,
        extracted_size_bytes=8192,
        file_count=file_count,
        python_file_count=py_count,
        relative_files=[],
        workspace_path=workspace,
    )


def _write_repo_file(root: Path, rel_path: str, content: str | bytes) -> None:
    target = root / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        target.write_bytes(content)
    else:
        target.write_text(content, encoding="utf-8")


def test_ast_analyzer_extracts_symbols_routes_db_auth_calls_and_tests_without_execution(
    tmp_path: Path,
) -> None:
    side_effect_marker = tmp_path / "executed_marker.txt"

    _write_repo_file(
        tmp_path,
        "requirements.txt",
        "fastapi==0.115.0\nsqlalchemy>=2.0.0\npyjwt==2.9.0\n",
    )
    _write_repo_file(
        tmp_path,
        "pyproject.toml",
        '[project]\nname = "demo"\ndependencies = ["pytest>=8.0", "passlib[bcrypt]"]\n',
    )
    _write_repo_file(tmp_path, "app/__init__.py", "")
    _write_repo_file(
        tmp_path,
        "app/models.py",
        """from sqlalchemy import create_engine, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

engine = create_engine("sqlite:///:memory:")
SessionLocal = sessionmaker(bind=engine)


class Base(DeclarativeBase):
    pass


class User(Base):
    \"\"\"User ORM model.\"\"\"
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)

    def display_label(self, prefix: str = "user") -> str:
        return f"{prefix}:{self.id}"


def get_db() -> Session:
    db = SessionLocal()
    return db


def find_user(db: Session, user_id: int) -> User | None:
    stmt = select(User)
    return db.scalars(stmt).scalar_one_or_none()
""",
    )
    _write_repo_file(
        tmp_path,
        "app/auth.py",
        f"""from pathlib import Path
import jwt
from fastapi import Depends
from fastapi.security import OAuth2PasswordBearer
from passlib.context import CryptContext

# Prove static analysis never executes module-level code:
Path({str(side_effect_marker)!r}).write_text("ran", encoding="utf-8")

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/users/login")
pwd_context = CryptContext(schemes=["bcrypt"])


def create_access_token(subject: str, *, expires_minutes: int = 30) -> str:
    return jwt.encode({{"sub": subject}}, "secret", algorithm="HS256")


def verify_token(token: str = Depends(oauth2_scheme)) -> dict[str, str]:
    return jwt.decode(token, "secret", algorithms=["HS256"])


def get_current_user(payload: dict[str, str] = Depends(verify_token)) -> str:
    return payload["sub"]
""",
    )
    _write_repo_file(
        tmp_path,
        "app/routers/users.py",
        """from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.auth import create_access_token, get_current_user
from app.models import get_db

router = APIRouter(prefix="/users")


class TokenOut(BaseModel):
    access_token: str


@router.post("/login", response_model=TokenOut, status_code=200)
async def login(username: str, db=Depends(get_db)) -> TokenOut:
    token = create_access_token(username)
    return TokenOut(access_token=token)


@router.get("/me")
def read_me(current_user: str = Depends(get_current_user), db=Depends(get_db)) -> dict[str, str]:
    return {"user": current_user}
""",
    )
    _write_repo_file(
        tmp_path,
        "app/main.py",
        """from fastapi import FastAPI
from app.routers.users import router as users_router

app = FastAPI()
app.include_router(users_router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
""",
    )
    _write_repo_file(
        tmp_path,
        "tests/test_users.py",
        """import unittest
import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.mark.anyio
async def test_login_route() -> None:
    client = TestClient(app)
    assert client is not None


class TestAuthUnit(unittest.TestCase):
    def test_helper(self) -> None:
        self.assertTrue(True)
""",
    )

    analyzer = PythonASTAnalyzer()
    result = analyzer.analyze_workspace(
        tmp_path,
        snapshot=_make_snapshot(tmp_path, file_count=8, py_count=6),
    )

    assert not side_effect_marker.exists()
    assert result.commit_sha == SAMPLE_SHA
    assert result.file_stats.python_files_found == 6
    assert result.file_stats.python_files_analyzed == 6
    assert result.file_stats.python_files_skipped == 0
    assert result.warnings == []

    class_names = {c.qualified_name for c in result.symbols.classes}
    assert {"Base", "User", "TokenOut", "TestAuthUnit"}.issubset(class_names)

    user_cls = next(c for c in result.symbols.classes if c.qualified_name == "User")
    assert user_cls.file_path == "app/models.py"
    assert user_cls.start_line < user_cls.end_line
    assert user_cls.methods == ["display_label"]
    assert user_cls.docstring == "User ORM model."

    login_fn = next(f for f in result.symbols.functions if f.name == "login")
    assert login_fn.is_async is True
    assert login_fn.is_method is False
    assert login_fn.return_annotation == "TokenOut"
    assert [arg.name for arg in login_fn.arguments] == ["username", "db"]
    assert login_fn.arguments[0].annotation == "str"
    assert login_fn.arguments[1].has_default is True

    display_method = next(
        f for f in result.symbols.functions if f.qualified_name == "User.display_label"
    )
    assert display_method.is_method is True
    assert display_method.parent_class == "User"

    # Cross-file call resolution
    login_token_call = next(
        c
        for c in result.call_relationships
        if c.caller == "login" and c.callee == "create_access_token"
    )
    assert login_token_call.resolved_target == "create_access_token"
    assert login_token_call.target_file_path == "app/auth.py"

    # FastAPI routes
    route_map = {(tuple(r.http_methods), r.path): r for r in result.fastapi_routes}
    assert (("POST",), "/users/login") in route_map
    assert (("GET",), "/users/me") in route_map
    assert (("GET",), "/health") in route_map
    login_route = route_map[(("POST",), "/users/login")]
    assert login_route.response_model == "TokenOut"
    assert login_route.status_code == "200"
    assert login_route.dependencies == ["get_db"]

    # Database & Authentication patterns
    db_patterns = {p.pattern for p in result.database_patterns}
    assert {"database_driver", "orm_model", "session_or_engine", "query_or_transaction", "session_dependency"}.issubset(db_patterns)

    auth_patterns = {p.pattern for p in result.authentication_patterns}
    assert {"jwt_auth", "security_scheme", "password_hashing", "auth_dependency"}.issubset(auth_patterns)

    # External dependencies exclude stdlib (pathlib, unittest) & internal (app)
    assert {"fastapi", "sqlalchemy", "jwt", "passlib", "pytest", "pyjwt", "pydantic"}.issubset(
        set(result.external_dependencies)
    )
    assert "pathlib" not in result.external_dependencies
    assert "app" not in result.external_dependencies

    # Test discovery
    assert result.testing.test_files == ["tests/test_users.py"]
    assert {"pytest", "unittest", "fastapi.testclient"}.issubset(
        set(result.testing.frameworks)
    )
    assert {tf.qualified_name for tf in result.testing.test_functions} == {
        "test_login_route",
        "TestAuthUnit.test_helper",
    }


def test_ast_analyzer_handles_syntax_encoding_oversized_and_ignored_dirs(
    tmp_path: Path,
) -> None:
    _write_repo_file(tmp_path, "valid.py", "def ok() -> int:\n    return 1\n")
    _write_repo_file(tmp_path, "broken_syntax.py", "def broken(:\n    pass\n")
    _write_repo_file(tmp_path, "binary_bad.py", b"\xff\xfe\x00\x80")
    _write_repo_file(tmp_path, "too_large.py", "x = 1\n" * 200)
    _write_repo_file(tmp_path, "venv/lib/ignored.py", "def should_ignore(): pass\n")
    _write_repo_file(tmp_path, "pyproject.toml", "not = valid = toml [")

    analyzer = PythonASTAnalyzer(max_file_bytes=200)
    result = analyzer.analyze_workspace(
        tmp_path,
        snapshot=_make_snapshot(tmp_path, file_count=6, py_count=5),
    )

    assert result.file_stats.python_files_found == 4
    assert result.file_stats.python_files_analyzed == 1
    assert result.file_stats.python_files_skipped == 3
    assert [fn.name for fn in result.symbols.functions] == ["ok"]

    warnings_by_file = {w.file_path: w for w in result.warnings}
    assert warnings_by_file["broken_syntax.py"].warning_type == "syntax_error"
    assert warnings_by_file["broken_syntax.py"].line_number == 1
    assert warnings_by_file["binary_bad.py"].warning_type == "encoding_error"
    assert warnings_by_file["too_large.py"].warning_type == "file_too_large"
    assert warnings_by_file["pyproject.toml"].warning_type == "manifest_parse_error"


def test_ast_analyzer_namespace_package_router_deps_scrypt_and_no_set_add_false_positive(
    tmp_path: Path,
) -> None:
    _write_repo_file(
        tmp_path,
        "ns_app/security.py",
        """import hashlib

def hash_pw(pw: str) -> bytes:
    return hashlib.scrypt(pw.encode(), salt=b"salt", n=16384, r=8, p=1)
""",
    )
    _write_repo_file(
        tmp_path,
        "ns_app/routes.py",
        """from fastapi import APIRouter, Depends
from ns_app.security import hash_pw

def require_auth():
    pass

router = APIRouter(
    prefix="/v1",
    dependencies=[Depends(require_auth)],
)

@router.get("/items")
def get_items() -> list[str]:
    seen = set()
    seen.add("x")
    hash_pw("demo")
    return list(seen)
""",
    )
    _write_repo_file(
        tmp_path,
        "tests/helpers.py",
        "def make_payload() -> dict:\n    return {}\n",
    )
    _write_repo_file(
        tmp_path,
        "tests/test_routes.py",
        "def test_ok() -> None:\n    assert True\n",
    )

    analyzer = PythonASTAnalyzer()
    result = analyzer.analyze_workspace(
        tmp_path,
        snapshot=_make_snapshot(tmp_path, file_count=4, py_count=4),
    )

    assert "ns_app" not in result.external_dependencies
    assert result.database_patterns == []
    assert len(result.fastapi_routes) == 1
    assert result.fastapi_routes[0].dependencies == ["require_auth"]

    auth_patterns = {(p.pattern, p.start_line, p.symbol) for p in result.authentication_patterns}
    assert ("password_hashing", 4, "hashlib.scrypt") in auth_patterns
    assert ("auth_dependency", 9, "Depends(require_auth)") in auth_patterns

    assert result.testing.test_files == ["tests/test_routes.py"]
