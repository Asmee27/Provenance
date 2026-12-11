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

COMMIT_SHA = "1234567890abcdef1234567890abcdef12345678"


def _make_repo_zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for path, data in files.items():
            zf.writestr(path, data)
    return buf.getvalue()


@pytest.fixture(autouse=True)
def _reset_overrides():
    yield
    app.dependency_overrides.clear()


def test_snapshot_endpoint_success_defaults_to_main_and_cleans_up(tmp_path: Path) -> None:
    zip_bytes = _make_repo_zip(
        {
            f"student-projectpulse-{COMMIT_SHA[:7]}/app/main.py": b"from fastapi import FastAPI\n",
            f"student-projectpulse-{COMMIT_SHA[:7]}/app/auth.py": b"def verify(): pass\n",
            f"student-projectpulse-{COMMIT_SHA[:7]}/requirements.txt": b"fastapi\n",
        }
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/repos/student/projectpulse":
            return httpx.Response(
                200,
                json={
                    "full_name": "student/projectpulse",
                    "default_branch": "main",
                    "description": "Academic FastAPI app",
                    "language": "Python",
                    "size": 42,
                    "private": False,
                    "html_url": "https://github.com/student/projectpulse",
                },
            )
        if request.url.path == "/repos/student/projectpulse/branches/main":
            return httpx.Response(200, json={"commit": {"sha": COMMIT_SHA}})
        if request.url.path == f"/repos/student/projectpulse/zipball/{COMMIT_SHA}":
            return httpx.Response(200, content=zip_bytes)
        return httpx.Response(404)

    app.dependency_overrides[get_github_service] = lambda: GitHubService(
        workspace_base_dir=tmp_path,
        transport=httpx.MockTransport(handler),
    )

    response = client.post(
        "/api/v1/repositories/snapshot",
        json={"repository_url": "https://github.com/student/projectpulse"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["repository_url"] == "https://github.com/student/projectpulse"
    assert body["owner"] == "student"
    assert body["name"] == "projectpulse"
    assert body["branch"] == "main"
    assert body["commit_sha"] == COMMIT_SHA
    assert body["immutable_ref"] == f"student/projectpulse@{COMMIT_SHA}"
    assert body["file_count"] == 3
    assert body["python_file_count"] == 2
    assert body["sample_files"] == ["app/auth.py", "app/main.py", "requirements.txt"]
    assert body["workspace_cleaned_up"] is True
    assert list(tmp_path.iterdir()) == []


def test_snapshot_endpoint_resolves_custom_branch(tmp_path: Path) -> None:
    zip_bytes = _make_repo_zip({"repo/main.py": b"print('hi')\n"})

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/repos/student/app":
            return httpx.Response(200, json={"default_branch": "main", "size": 2, "private": False})
        if request.url.raw_path == b"/repos/student/app/branches/feature%2Fjwt":
            return httpx.Response(200, json={"commit": {"sha": COMMIT_SHA}})
        if request.url.path == f"/repos/student/app/zipball/{COMMIT_SHA}":
            return httpx.Response(200, content=zip_bytes)
        return httpx.Response(404)

    app.dependency_overrides[get_github_service] = lambda: GitHubService(
        workspace_base_dir=tmp_path,
        transport=httpx.MockTransport(handler),
    )

    response = client.post(
        "/api/v1/repositories/snapshot",
        json={
            "repository_url": "https://github.com/student/app.git",
            "branch": "feature/jwt",
        },
    )

    assert response.status_code == 200
    assert response.json()["branch"] == "feature/jwt"
    assert response.json()["commit_sha"] == COMMIT_SHA


@pytest.mark.parametrize(
    ("mock_response", "expected_status"),
    [
        (httpx.Response(404), 404),
        (httpx.Response(200, json={"private": True, "size": 1}), 403),
        (httpx.Response(429), 429),
        (httpx.Response(200, json={"private": False, "size": 999999}), 413),
    ],
)
def test_snapshot_endpoint_maps_github_errors(
    tmp_path: Path,
    mock_response: httpx.Response,
    expected_status: int,
) -> None:
    app.dependency_overrides[get_github_service] = lambda: GitHubService(
        max_repo_size_bytes=1024,
        workspace_base_dir=tmp_path,
        transport=httpx.MockTransport(lambda _r: mock_response),
    )

    response = client.post(
        "/api/v1/repositories/snapshot",
        json={"repository_url": "https://github.com/student/app"},
    )

    assert response.status_code == expected_status


def test_snapshot_endpoint_rejects_invalid_url_and_unsafe_archive(tmp_path: Path) -> None:
    app.dependency_overrides[get_github_service] = lambda: GitHubService(
        workspace_base_dir=tmp_path,
        transport=httpx.MockTransport(lambda _r: httpx.Response(404)),
    )
    bad_url_resp = client.post(
        "/api/v1/repositories/snapshot",
        json={"repository_url": "https://gitlab.com/student/app"},
    )
    assert bad_url_resp.status_code == 400

    evil_zip = _make_repo_zip({"../../evil.py": b"import os\n"})

    def evil_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/repos/student/app":
            return httpx.Response(200, json={"default_branch": "main", "size": 1, "private": False})
        if request.url.path == "/repos/student/app/branches/main":
            return httpx.Response(200, json={"commit": {"sha": COMMIT_SHA}})
        return httpx.Response(200, content=evil_zip)

    app.dependency_overrides[get_github_service] = lambda: GitHubService(
        workspace_base_dir=tmp_path,
        transport=httpx.MockTransport(evil_handler),
    )
    unsafe_resp = client.post(
        "/api/v1/repositories/snapshot",
        json={"repository_url": "https://github.com/student/app"},
    )
    assert unsafe_resp.status_code == 422
    assert list(tmp_path.iterdir()) == []
