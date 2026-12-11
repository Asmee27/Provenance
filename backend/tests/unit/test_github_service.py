import io
import stat
import zipfile
from pathlib import Path

import httpx
import pytest

from app.services.github_service import (
    BranchNotFoundError,
    GitHubNetworkError,
    GitHubRateLimitError,
    GitHubService,
    InvalidBranchNameError,
    InvalidRepositoryURLError,
    PrivateRepositoryError,
    RepositoryNotFoundError,
    RepositoryTooLargeError,
    UnsafeRepositoryContentError,
    parse_github_url,
    validate_branch_name,
)

SAMPLE_SHA = "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2"


def _build_zip_bytes(
    files: dict[str, bytes],
    *,
    symlink_entry: tuple[str, str] | None = None,
) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, content in files.items():
            zf.writestr(name, content)
        if symlink_entry is not None:
            link_name, link_target = symlink_entry
            info = zipfile.ZipInfo(link_name)
            info.create_system = 3  # Unix
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(info, link_target.encode("utf-8"))
    return buf.getvalue()


@pytest.mark.parametrize(
    ("raw_url", "expected_owner", "expected_name"),
    [
        ("https://github.com/octocat/Hello-World", "octocat", "Hello-World"),
        ("https://github.com/octocat/Hello-World.git", "octocat", "Hello-World"),
        ("https://www.github.com/fastapi/fastapi/", "fastapi", "fastapi"),
    ],
)
def test_parse_github_url_valid(raw_url: str, expected_owner: str, expected_name: str) -> None:
    ident = parse_github_url(raw_url)
    assert ident.owner == expected_owner
    assert ident.name == expected_name
    assert ident.canonical_url == f"https://github.com/{expected_owner}/{expected_name}"


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "   ",
        "http://github.com/octocat/Hello-World",
        "git@github.com:octocat/Hello-World.git",
        "file:///etc/passwd",
        "https://gitlab.com/octocat/Hello-World",
        "https://evil-github.com/octocat/Hello-World",
        "https://127.0.0.1/octocat/Hello-World",
        "https://user:token@github.com/octocat/Hello-World",
        "https://github.com:8443/octocat/Hello-World",
        "https://github.com/octocat/Hello-World?tab=readme",
        "https://github.com/octocat/Hello-World#section",
        "https://github.com/octocat",
        "https://github.com/octocat/Hello-World/tree/main",
        "https://github.com/octocat/../secret",
        "https://github.com/-bad/repo",
    ],
)
def test_parse_github_url_rejects_invalid_and_disallowed_urls(bad_url: str) -> None:
    with pytest.raises(InvalidRepositoryURLError):
        parse_github_url(bad_url)


def test_validate_branch_name() -> None:
    assert validate_branch_name(None) == "main"
    assert validate_branch_name("feature/jwt-auth") == "feature/jwt-auth"

    for invalid in ("", "  ", "bad branch", "a..b", "/lead", "trail.lock", "bad\\name"):
        with pytest.raises(InvalidBranchNameError):
            validate_branch_name(invalid)


@pytest.mark.anyio
async def test_checkout_snapshot_resolves_commit_redirects_safely_and_cleans_up(
    tmp_path: Path,
) -> None:
    archive_bytes = _build_zip_bytes(
        {
            f"octocat-demo-{SAMPLE_SHA[:7]}/README.md": b"# Demo",
            f"octocat-demo-{SAMPLE_SHA[:7]}/app/main.py": b"from fastapi import FastAPI\n",
        }
    )
    codeload_auth_headers: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.github.com":
            if request.url.path == "/repos/octocat/demo":
                return httpx.Response(
                    200,
                    json={
                        "full_name": "octocat/demo",
                        "default_branch": "main",
                        "description": "Demo FastAPI repo",
                        "language": "Python",
                        "size": 12,
                        "private": False,
                        "html_url": "https://github.com/octocat/demo",
                    },
                )
            if request.url.path == "/repos/octocat/demo/branches/main":
                return httpx.Response(200, json={"commit": {"sha": SAMPLE_SHA}})
            if request.url.path == f"/repos/octocat/demo/zipball/{SAMPLE_SHA}":
                return httpx.Response(
                    302,
                    headers={"Location": "https://codeload.github.com/octocat/demo/zip/snapshot"},
                )
        if request.url.host == "codeload.github.com":
            codeload_auth_headers.append(request.headers.get("Authorization"))
            return httpx.Response(200, content=archive_bytes)
        return httpx.Response(404)

    service = GitHubService(
        github_token="ghp_test_secret",
        workspace_base_dir=tmp_path,
        transport=httpx.MockTransport(handler),
    )

    workspace_parent: Path | None = None
    async with service.checkout_snapshot(
        repository_url="https://github.com/octocat/demo.git",
        branch=None,
    ) as snapshot:
        workspace_parent = snapshot.workspace_path.parent
        assert snapshot.repository_url == "https://github.com/octocat/demo"
        assert snapshot.branch == "main"
        assert snapshot.commit_sha == SAMPLE_SHA
        assert snapshot.file_count == 2
        assert snapshot.python_file_count == 1
        assert snapshot.relative_files == ["README.md", "app/main.py"]
        assert (snapshot.workspace_path / "app" / "main.py").is_file()
        assert codeload_auth_headers == [None]

    assert workspace_parent is not None
    assert not workspace_parent.exists()


@pytest.mark.anyio
async def test_checkout_snapshot_blocks_disallowed_redirect_host(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/repos/octocat/demo":
            return httpx.Response(200, json={"default_branch": "main", "size": 5, "private": False})
        if request.url.path == "/repos/octocat/demo/branches/main":
            return httpx.Response(200, json={"commit": {"sha": SAMPLE_SHA}})
        if request.url.path == f"/repos/octocat/demo/zipball/{SAMPLE_SHA}":
            return httpx.Response(
                302,
                headers={"Location": "https://evil.example.com/payload.zip"},
            )
        return httpx.Response(404)

    service = GitHubService(
        workspace_base_dir=tmp_path,
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(InvalidRepositoryURLError, match="disallowed host"):
        async with service.checkout_snapshot(repository_url="https://github.com/octocat/demo"):
            pass

    assert list(tmp_path.iterdir()) == []


@pytest.mark.anyio
async def test_checkout_snapshot_blocks_zip_slip_and_symlinks_and_cleans_up(
    tmp_path: Path,
) -> None:
    traversal_zip = _build_zip_bytes({"../../outside.txt": b"pwned"})

    def make_handler(archive: bytes):
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/repos/octocat/demo":
                return httpx.Response(200, json={"default_branch": "main", "size": 5, "private": False})
            if request.url.path == "/repos/octocat/demo/branches/main":
                return httpx.Response(200, json={"commit": {"sha": SAMPLE_SHA}})
            return httpx.Response(200, content=archive)

        return handler

    traversal_service = GitHubService(
        workspace_base_dir=tmp_path,
        transport=httpx.MockTransport(make_handler(traversal_zip)),
    )
    with pytest.raises(UnsafeRepositoryContentError, match="traversal"):
        async with traversal_service.checkout_snapshot(
            repository_url="https://github.com/octocat/demo"
        ):
            pass
    assert not (tmp_path / "outside.txt").exists()
    assert list(tmp_path.iterdir()) == []

    symlink_zip = _build_zip_bytes(
        {"repo-sha/README.md": b"ok"},
        symlink_entry=("repo-sha/evil_link", "/etc/passwd"),
    )
    symlink_service = GitHubService(
        workspace_base_dir=tmp_path,
        transport=httpx.MockTransport(make_handler(symlink_zip)),
    )
    with pytest.raises(UnsafeRepositoryContentError, match="Symlink"):
        async with symlink_service.checkout_snapshot(
            repository_url="https://github.com/octocat/demo"
        ):
            pass
    assert list(tmp_path.iterdir()) == []


@pytest.mark.anyio
async def test_checkout_snapshot_enforces_size_and_file_count_limits(tmp_path: Path) -> None:
    def oversized_metadata_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"default_branch": "main", "size": 500, "private": False})

    meta_service = GitHubService(
        max_repo_size_bytes=1024,
        workspace_base_dir=tmp_path,
        transport=httpx.MockTransport(oversized_metadata_handler),
    )
    with pytest.raises(RepositoryTooLargeError):
        async with meta_service.checkout_snapshot(
            repository_url="https://github.com/octocat/demo"
        ):
            pass
    assert list(tmp_path.iterdir()) == []

    bomb_zip = _build_zip_bytes({"repo-sha/big.txt": b"A" * 5000})

    def bomb_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/repos/octocat/demo":
            return httpx.Response(200, json={"default_branch": "main", "size": 1, "private": False})
        if request.url.path == "/repos/octocat/demo/branches/main":
            return httpx.Response(200, json={"commit": {"sha": SAMPLE_SHA}})
        return httpx.Response(200, content=bomb_zip)

    bomb_service = GitHubService(
        max_repo_size_bytes=2048,
        workspace_base_dir=tmp_path,
        transport=httpx.MockTransport(bomb_handler),
    )
    with pytest.raises(RepositoryTooLargeError):
        async with bomb_service.checkout_snapshot(
            repository_url="https://github.com/octocat/demo"
        ):
            pass
    assert list(tmp_path.iterdir()) == []


@pytest.mark.anyio
async def test_github_service_error_cases(tmp_path: Path) -> None:
    private_service = GitHubService(
        workspace_base_dir=tmp_path,
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(200, json={"private": True, "size": 1})
        ),
    )
    with pytest.raises(PrivateRepositoryError):
        async with private_service.checkout_snapshot(repository_url="https://github.com/a/b"):
            pass

    missing_repo_service = GitHubService(
        workspace_base_dir=tmp_path,
        transport=httpx.MockTransport(lambda _r: httpx.Response(404)),
    )
    with pytest.raises(RepositoryNotFoundError):
        async with missing_repo_service.checkout_snapshot(repository_url="https://github.com/a/b"):
            pass

    def missing_branch_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/repos/a/b":
            return httpx.Response(200, json={"private": False, "size": 1, "default_branch": "main"})
        return httpx.Response(404)

    missing_branch_service = GitHubService(
        workspace_base_dir=tmp_path,
        transport=httpx.MockTransport(missing_branch_handler),
    )
    with pytest.raises(BranchNotFoundError):
        async with missing_branch_service.checkout_snapshot(
            repository_url="https://github.com/a/b",
            branch="nonexistent",
        ):
            pass

    rate_limit_service = GitHubService(
        workspace_base_dir=tmp_path,
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(403, headers={"X-RateLimit-Remaining": "0"})
        ),
    )
    with pytest.raises(GitHubRateLimitError):
        async with rate_limit_service.checkout_snapshot(repository_url="https://github.com/a/b"):
            pass

    timeout_service = GitHubService(
        workspace_base_dir=tmp_path,
        transport=httpx.MockTransport(
            lambda req: (_ for _ in ()).throw(httpx.ReadTimeout("timeout", request=req))
        ),
    )
    with pytest.raises(GitHubNetworkError, match="timed out"):
        async with timeout_service.checkout_snapshot(repository_url="https://github.com/a/b"):
            pass
