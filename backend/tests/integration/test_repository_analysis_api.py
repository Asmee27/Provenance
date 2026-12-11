import io
import zipfile
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.v1.repositories import get_github_service
from app.main import app
from app.services.github_service import GitHubService

client = TestClient(app)

COMMIT_SHA = "abcdef1234567890abcdef1234567890abcdef12"


def _make_repo_zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for path, data in files.items():
            zf.writestr(path, data)
    return buf.getvalue()


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


def test_analyze_endpoint_accepts_snapshot_metadata_with_pinned_commit_sha(
    tmp_path: Path,
) -> None:
    zip_bytes = _make_repo_zip(
        {
            f"student-demo-{COMMIT_SHA[:7]}/requirements.txt": b"fastapi==0.115.0\npytest==8.0.0\n",
            f"student-demo-{COMMIT_SHA[:7]}/app/main.py": (
                b"from fastapi import FastAPI, Depends\n"
                b"app = FastAPI()\n"
                b"def get_db(): pass\n"
                b"@app.get('/items')\n"
                b"async def list_items(db=Depends(get_db)) -> list[str]:\n"
                b"    return []\n"
            ),
            f"student-demo-{COMMIT_SHA[:7]}/app/broken.py": b"def bad(:\n",
            f"student-demo-{COMMIT_SHA[:7]}/tests/test_items.py": (
                b"import pytest\n"
                b"def test_list_items():\n"
                b"    assert True\n"
            ),
        }
    )
    requested_paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested_paths.append(request.url.path)
        if request.url.path == "/repos/student/demo":
            return httpx.Response(
                200,
                json={"full_name": "student/demo", "default_branch": "main", "size": 10, "private": False},
            )
        if request.url.path == f"/repos/student/demo/zipball/{COMMIT_SHA}":
            return httpx.Response(200, content=zip_bytes)
        return httpx.Response(404)

    app.dependency_overrides[get_github_service] = lambda: GitHubService(
        workspace_base_dir=tmp_path,
        transport=httpx.MockTransport(handler),
    )

    # Pass Phase 3 snapshot-like payload directly (with extra fields ignored cleanly)
    response = client.post(
        "/api/v1/repositories/analyze",
        json={
            "repository_url": "https://github.com/student/demo",
            "branch": "main",
            "commit_sha": COMMIT_SHA,
            "file_count": 4,
            "workspace_cleaned_up": True,
        },
    )

    assert response.status_code == 200
    body = response.json()
    # Pinned commit_sha skips branch resolution call
    assert not any("/branches/" in p for p in requested_paths)
    assert body["commit_sha"] == COMMIT_SHA
    assert body["immutable_ref"] == f"student/demo@{COMMIT_SHA}"
    assert body["file_stats"]["python_files_found"] == 3
    assert body["file_stats"]["python_files_analyzed"] == 2
    assert body["file_stats"]["python_files_skipped"] == 1
    assert len(body["fastapi_routes"]) == 1
    assert body["fastapi_routes"][0]["path"] == "/items"
    assert body["fastapi_routes"][0]["http_methods"] == ["GET"]
    assert body["fastapi_routes"][0]["dependencies"] == ["get_db"]
    assert body["testing"]["frameworks"] == ["pytest"]
    assert body["testing"]["test_files"] == ["tests/test_items.py"]
    assert body["warnings"][0]["warning_type"] == "syntax_error"
    assert body["workspace_cleaned_up"] is True
    assert list(tmp_path.iterdir()) == []


def test_analyze_endpoint_resolves_branch_when_commit_sha_omitted(tmp_path: Path) -> None:
    zip_bytes = _make_repo_zip({"repo/service.py": b"def ping() -> str:\n    return 'pong'\n"})

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/repos/student/demo":
            return httpx.Response(200, json={"default_branch": "main", "size": 5, "private": False})
        if request.url.path == "/repos/student/demo/branches/main":
            return httpx.Response(200, json={"commit": {"sha": COMMIT_SHA}})
        if request.url.path == f"/repos/student/demo/zipball/{COMMIT_SHA}":
            return httpx.Response(200, content=zip_bytes)
        return httpx.Response(404)

    app.dependency_overrides[get_github_service] = lambda: GitHubService(
        workspace_base_dir=tmp_path,
        transport=httpx.MockTransport(handler),
    )

    response = client.post(
        "/api/v1/repositories/analyze",
        json={"repository_url": "https://github.com/student/demo"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["branch"] == "main"
    assert body["commit_sha"] == COMMIT_SHA
    assert body["symbols"]["functions"][0]["name"] == "ping"
    assert body["workspace_cleaned_up"] is True


def test_analyze_endpoint_rejects_invalid_commit_sha_and_missing_repo(
    tmp_path: Path,
) -> None:
    app.dependency_overrides[get_github_service] = lambda: GitHubService(
        workspace_base_dir=tmp_path,
        transport=httpx.MockTransport(lambda _r: httpx.Response(404)),
    )

    bad_sha_resp = client.post(
        "/api/v1/repositories/analyze",
        json={
            "repository_url": "https://github.com/student/demo",
            "commit_sha": "z" * 40,
        },
    )
    assert bad_sha_resp.status_code == 400

    missing_repo_resp = client.post(
        "/api/v1/repositories/analyze",
        json={"repository_url": "https://github.com/student/missing"},
    )
    assert missing_repo_resp.status_code == 404
