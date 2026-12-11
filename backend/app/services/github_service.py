import os
import re
import shutil
import stat
import tempfile
import zipfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any
from urllib.parse import quote, urljoin, urlsplit

import httpx

from app.config import Settings, settings

_OWNER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")
_REPO_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
_COMMIT_SHA_RE = re.compile(r"^[0-9a-fA-F]{40}$")
_INVALID_BRANCH_CHARS_RE = re.compile(r"[\x00-\x1f\x7f\s\\~^:?*\[]")

_ALLOWED_GITHUB_HOSTS = {"github.com", "www.github.com"}
_ALLOWED_ARCHIVE_DOWNLOAD_HOSTS = {
    "api.github.com",
    "codeload.github.com",
    "github.com",
    "objects.githubusercontent.com",
}


class GitHubIntegrationError(Exception):
    """Base error for GitHub URL validation, API resolution, and snapshot creation."""


class InvalidRepositoryURLError(GitHubIntegrationError):
    """Raised when the supplied repository URL is invalid or targets a disallowed host."""


class InvalidBranchNameError(GitHubIntegrationError):
    """Raised when the requested Git branch name is invalid."""


class RepositoryNotFoundError(GitHubIntegrationError):
    """Raised when the target repository does not exist or is inaccessible."""


class PrivateRepositoryError(GitHubIntegrationError):
    """Raised when the target repository is private."""


class RepositoryAccessDeniedError(GitHubIntegrationError):
    """Raised when GitHub denies access to the target repository."""


class BranchNotFoundError(GitHubIntegrationError):
    """Raised when the requested branch does not exist on the repository."""


class GitHubRateLimitError(GitHubIntegrationError):
    """Raised when GitHub API rate limits prevent completing the request."""


class RepositoryTooLargeError(GitHubIntegrationError):
    """Raised when repository metadata, archive, or extracted files exceed configured limits."""


class UnsafeRepositoryContentError(GitHubIntegrationError):
    """Raised when an archive is corrupt or contains unsafe paths or symlinks."""


class GitHubNetworkError(GitHubIntegrationError):
    """Raised on network timeouts, connection errors, or unexpected GitHub API responses."""


@dataclass(frozen=True)
class GitHubRepoIdentifier:
    """Validated GitHub repository owner, name, and canonical HTTPS URL."""

    owner: str
    name: str
    canonical_url: str

    @property
    def full_name(self) -> str:
        return f"{self.owner}/{self.name}"


@dataclass(frozen=True)
class GitHubRepoMetadata:
    """Public repository metadata retrieved from the GitHub REST API."""

    owner: str
    name: str
    full_name: str
    default_branch: str
    description: str | None
    primary_language: str | None
    reported_size_kb: int
    is_private: bool
    html_url: str


@dataclass(frozen=True)
class RepositorySnapshot:
    """Immutable repository snapshot checked out at a resolved commit SHA."""

    repository_url: str
    owner: str
    name: str
    full_name: str
    branch: str
    default_branch: str
    commit_sha: str
    description: str | None
    primary_language: str | None
    reported_size_kb: int
    archive_size_bytes: int
    extracted_size_bytes: int
    file_count: int
    python_file_count: int
    relative_files: list[str]
    workspace_path: Path


def parse_github_url(raw_url: str) -> GitHubRepoIdentifier:
    """Validate and canonicalize a public GitHub HTTPS repository URL."""
    if not raw_url or not raw_url.strip():
        raise InvalidRepositoryURLError("Repository URL must not be empty.")

    trimmed = raw_url.strip()
    if any(ch in trimmed for ch in ("\x00", "\\")):
        raise InvalidRepositoryURLError("Repository URL contains illegal characters.")

    parsed = urlsplit(trimmed)
    if parsed.scheme.lower() != "https":
        raise InvalidRepositoryURLError("Only HTTPS GitHub repository URLs are supported.")

    if parsed.username is not None or parsed.password is not None:
        raise InvalidRepositoryURLError("Repository URL must not include embedded credentials.")

    if parsed.port is not None:
        raise InvalidRepositoryURLError("Repository URL must not specify a custom port.")

    if parsed.query or parsed.fragment:
        raise InvalidRepositoryURLError("Repository URL must not include query parameters or fragments.")

    hostname = (parsed.hostname or "").lower()
    if hostname not in _ALLOWED_GITHUB_HOSTS:
        raise InvalidRepositoryURLError(
            "Only github.com repository URLs are permitted."
        )

    if ".." in parsed.path or "%2e" in parsed.path.lower():
        raise InvalidRepositoryURLError("Repository URL path contains invalid traversal sequences.")

    segments = [seg for seg in parsed.path.split("/") if seg]
    if len(segments) != 2:
        raise InvalidRepositoryURLError(
            "Repository URL must follow https://github.com/<owner>/<repo>."
        )

    owner, repo_part = segments
    repo_name = repo_part[:-4] if repo_part.endswith(".git") else repo_part

    if not _OWNER_RE.match(owner):
        raise InvalidRepositoryURLError(f"Invalid GitHub owner name: '{owner}'.")

    if (
        not repo_name
        or repo_name in {".", ".."}
        or ".." in repo_name
        or not _REPO_RE.match(repo_name)
    ):
        raise InvalidRepositoryURLError(f"Invalid GitHub repository name: '{repo_part}'.")

    canonical_url = f"https://github.com/{owner}/{repo_name}"
    return GitHubRepoIdentifier(owner=owner, name=repo_name, canonical_url=canonical_url)


def validate_branch_name(branch: str | None) -> str:
    """Validate and normalize a branch name, defaulting to 'main' when omitted."""
    if branch is None:
        return "main"

    cleaned = branch.strip()
    if not cleaned:
        raise InvalidBranchNameError("Branch name must not be blank.")

    if (
        _INVALID_BRANCH_CHARS_RE.search(cleaned)
        or ".." in cleaned
        or "@{" in cleaned
        or "//" in cleaned
        or cleaned.startswith("/")
        or cleaned.endswith("/")
        or cleaned.startswith(".")
        or cleaned.endswith(".")
        or cleaned.endswith(".lock")
    ):
        raise InvalidBranchNameError(f"Invalid Git branch name: '{branch}'.")

    return cleaned


def _remove_readonly_on_exc(func: Any, path: str, _exc_info: BaseException) -> None:
    os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
    func(path)


def cleanup_workspace(workspace_path: Path) -> None:
    """Securely remove a temporary repository workspace directory."""
    if workspace_path.exists():
        shutil.rmtree(workspace_path, onexc=_remove_readonly_on_exc)


def _ensure_safe_archive_member_parts(filename: str) -> PurePosixPath:
    if not filename or "\x00" in filename or "\\" in filename:
        raise UnsafeRepositoryContentError(
            f"Archive contains unsafe file path: {filename!r}"
        )

    win_path = PureWindowsPath(filename)
    if win_path.drive or filename.startswith("/"):
        raise UnsafeRepositoryContentError(
            f"Archive contains absolute path: {filename!r}"
        )

    posix_path = PurePosixPath(filename)
    if posix_path.is_absolute() or ".." in posix_path.parts:
        raise UnsafeRepositoryContentError(
            f"Archive path attempts directory traversal: {filename!r}"
        )

    return posix_path


def _extract_zip_safely(
    archive_path: Path,
    workspace_dir: Path,
    *,
    max_extracted_bytes: int,
    max_files: int,
) -> tuple[int, int, int, list[str]]:
    workspace_resolved = workspace_dir.resolve()

    try:
        zf = zipfile.ZipFile(archive_path, "r")
    except (zipfile.BadZipFile, OSError) as exc:
        raise UnsafeRepositoryContentError(
            f"Downloaded repository archive is invalid or corrupt: {exc}"
        ) from exc

    with zf:
        infos = zf.infolist()
        non_dir_entries: list[tuple[zipfile.ZipInfo, PurePosixPath]] = []

        for info in infos:
            mode = (info.external_attr >> 16) & 0o170000
            if stat.S_ISLNK(mode):
                raise UnsafeRepositoryContentError(
                    f"Symlink entries are not permitted in repository archives: {info.filename!r}"
                )

            posix_path = _ensure_safe_archive_member_parts(info.filename)
            if info.is_dir():
                continue

            if not posix_path.parts:
                continue
            non_dir_entries.append((info, posix_path))

        strip_wrapper = False
        if non_dir_entries:
            top_levels = {path.parts[0] for _, path in non_dir_entries}
            if len(top_levels) == 1 and all(len(path.parts) >= 2 for _, path in non_dir_entries):
                strip_wrapper = True

        total_extracted_bytes = 0
        file_count = 0
        python_file_count = 0
        relative_files: list[str] = []

        for info, posix_path in non_dir_entries:
            rel_parts = posix_path.parts[1:] if strip_wrapper else posix_path.parts
            if not rel_parts:
                continue

            file_count += 1
            if file_count > max_files:
                raise RepositoryTooLargeError(
                    f"Repository exceeds maximum allowed file count of {max_files}."
                )

            rel_posix = PurePosixPath(*rel_parts)
            target_path = (workspace_resolved / Path(*rel_parts)).resolve()
            if not target_path.is_relative_to(workspace_resolved):
                raise UnsafeRepositoryContentError(
                    f"Archive entry escapes workspace boundary: {info.filename!r}"
                )

            target_path.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, target_path.open("wb") as dst:
                while chunk := src.read(65536):
                    total_extracted_bytes += len(chunk)
                    if total_extracted_bytes > max_extracted_bytes:
                        raise RepositoryTooLargeError(
                            f"Extracted repository exceeds maximum size of {max_extracted_bytes} bytes."
                        )
                    dst.write(chunk)

            rel_str = rel_posix.as_posix()
            relative_files.append(rel_str)
            if rel_str.lower().endswith(".py"):
                python_file_count += 1

    relative_files.sort()
    return total_extracted_bytes, file_count, python_file_count, relative_files


class GitHubService:
    """Modular service for validating, resolving, and snapshotting public GitHub repos."""

    def __init__(
        self,
        *,
        api_base_url: str = "https://api.github.com",
        github_token: str | None = None,
        timeout_seconds: float = 30.0,
        max_repo_size_bytes: int = 50 * 1024 * 1024,
        max_repo_files: int = 5000,
        workspace_base_dir: Path | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_base_url = api_base_url.strip().rstrip("/")
        self._token = github_token.strip() if github_token and github_token.strip() else None
        self._timeout_seconds = timeout_seconds
        self._max_repo_size_bytes = max_repo_size_bytes
        self._max_repo_files = max_repo_files
        self._workspace_base_dir = workspace_base_dir
        self._transport = transport

        api_host = (urlsplit(self._api_base_url).hostname or "").lower()
        self._allowed_download_hosts = _ALLOWED_ARCHIVE_DOWNLOAD_HOSTS | (
            {api_host} if api_host else set()
        )
        self._api_scheme = urlsplit(self._api_base_url).scheme.lower()

    @classmethod
    def from_settings(cls, app_settings: Settings | None = None) -> "GitHubService":
        cfg = app_settings or settings
        base_dir = (
            Path(cfg.repo_workspace_base_dir).resolve()
            if cfg.repo_workspace_base_dir
            else None
        )
        return cls(
            api_base_url=cfg.github_api_base_url,
            github_token=cfg.github_token,
            timeout_seconds=cfg.github_timeout_seconds,
            max_repo_size_bytes=cfg.max_repo_size_bytes,
            max_repo_files=cfg.max_repo_files,
            workspace_base_dir=base_dir,
        )

    def _build_api_headers(self, *, include_auth: bool = True) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "ProjectPulse/0.1.0",
        }
        if include_auth and self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        return headers

    def _raise_for_github_status(
        self,
        response: httpx.Response,
        *,
        not_found_exc: GitHubIntegrationError,
        context_label: str,
    ) -> None:
        status_code = response.status_code
        if status_code < 400:
            return

        if status_code == 404:
            raise not_found_exc

        if status_code == 429:
            raise GitHubRateLimitError("GitHub API rate limit exceeded. Try again later.")

        if status_code == 403:
            remaining = response.headers.get("X-RateLimit-Remaining")
            body_text = response.text.lower()
            if remaining == "0" or "rate limit" in body_text:
                raise GitHubRateLimitError(
                    "GitHub API rate limit exceeded. Configure GITHUB_TOKEN or retry later."
                )
            raise RepositoryAccessDeniedError(
                f"Access denied by GitHub while {context_label}."
            )

        if status_code == 401:
            raise RepositoryAccessDeniedError(
                f"Authentication failed with GitHub while {context_label}."
            )

        raise GitHubNetworkError(
            f"GitHub API returned HTTP {status_code} while {context_label}."
        )

    async def _get_json(
        self,
        client: httpx.AsyncClient,
        url: str,
        *,
        not_found_exc: GitHubIntegrationError,
        context_label: str,
    ) -> dict[str, Any]:
        try:
            response = await client.get(url, headers=self._build_api_headers())
        except httpx.TimeoutException as exc:
            raise GitHubNetworkError(f"GitHub API request timed out while {context_label}.") from exc
        except httpx.RequestError as exc:
            raise GitHubNetworkError(f"GitHub API connection error while {context_label}: {exc}") from exc

        self._raise_for_github_status(
            response,
            not_found_exc=not_found_exc,
            context_label=context_label,
        )

        try:
            data = response.json()
        except ValueError as exc:
            raise GitHubNetworkError(
                f"GitHub API returned non-JSON response while {context_label}."
            ) from exc

        if not isinstance(data, dict):
            raise GitHubNetworkError(
                f"GitHub API returned unexpected payload shape while {context_label}."
            )
        return data

    async def fetch_repository_metadata(
        self,
        client: httpx.AsyncClient,
        repo: GitHubRepoIdentifier,
    ) -> GitHubRepoMetadata:
        """Fetch repository metadata and validate public availability and size."""
        url = f"{self._api_base_url}/repos/{repo.owner}/{repo.name}"
        data = await self._get_json(
            client,
            url,
            not_found_exc=RepositoryNotFoundError(
                f"Repository '{repo.full_name}' was not found or is private."
            ),
            context_label=f"fetching metadata for '{repo.full_name}'",
        )

        if bool(data.get("private")):
            raise PrivateRepositoryError(
                f"Repository '{repo.full_name}' is private. Only public repositories are supported."
            )

        reported_size_kb = int(data.get("size") or 0)
        if reported_size_kb * 1024 > self._max_repo_size_bytes:
            raise RepositoryTooLargeError(
                f"Repository '{repo.full_name}' ({reported_size_kb} KB) exceeds maximum size limit of "
                f"{self._max_repo_size_bytes} bytes."
            )

        return GitHubRepoMetadata(
            owner=repo.owner,
            name=repo.name,
            full_name=str(data.get("full_name") or repo.full_name),
            default_branch=str(data.get("default_branch") or "main"),
            description=data.get("description"),
            primary_language=data.get("language"),
            reported_size_kb=reported_size_kb,
            is_private=False,
            html_url=str(data.get("html_url") or repo.canonical_url),
        )

    async def resolve_branch_commit(
        self,
        client: httpx.AsyncClient,
        repo: GitHubRepoIdentifier,
        branch: str,
    ) -> str:
        """Resolve a branch name on GitHub to an exact 40-character commit SHA."""
        encoded_branch = quote(branch, safe="")
        url = f"{self._api_base_url}/repos/{repo.owner}/{repo.name}/branches/{encoded_branch}"
        data = await self._get_json(
            client,
            url,
            not_found_exc=BranchNotFoundError(
                f"Branch '{branch}' was not found in repository '{repo.full_name}'."
            ),
            context_label=f"resolving branch '{branch}' for '{repo.full_name}'",
        )

        commit_obj = data.get("commit")
        sha = commit_obj.get("sha") if isinstance(commit_obj, dict) else None
        if not isinstance(sha, str) or not _COMMIT_SHA_RE.match(sha):
            raise GitHubNetworkError(
                f"GitHub API returned an invalid commit SHA for branch '{branch}'."
            )
        return sha.lower()

    def _validate_redirect_url(self, current_url: str, location: str) -> str:
        resolved = urljoin(current_url, location)
        parts = urlsplit(resolved)
        scheme = parts.scheme.lower()
        host = (parts.hostname or "").lower()

        allowed_schemes = {"https"} | ({self._api_scheme} if self._api_scheme else set())
        if scheme not in allowed_schemes or host not in self._allowed_download_hosts:
            raise InvalidRepositoryURLError(
                f"Blocked redirect to disallowed host '{host}' during archive download."
            )
        return resolved

    async def _download_commit_archive(
        self,
        client: httpx.AsyncClient,
        repo: GitHubRepoIdentifier,
        commit_sha: str,
        archive_path: Path,
    ) -> int:
        current_url = f"{self._api_base_url}/repos/{repo.owner}/{repo.name}/zipball/{commit_sha}"
        api_host = (urlsplit(self._api_base_url).hostname or "").lower()

        for _ in range(4):
            current_host = (urlsplit(current_url).hostname or "").lower()
            headers = self._build_api_headers(include_auth=(current_host == api_host))
            try:
                async with client.stream("GET", current_url, headers=headers) as response:
                    if response.status_code in {301, 302, 303, 307, 308}:
                        location = response.headers.get("Location")
                        if not location:
                            raise GitHubNetworkError("GitHub archive redirect missing Location header.")
                        current_url = self._validate_redirect_url(current_url, location)
                        continue

                    if response.status_code >= 400:
                        await response.aread()
                        self._raise_for_github_status(
                            response,
                            not_found_exc=RepositoryNotFoundError(
                                f"Commit archive for '{repo.full_name}@{commit_sha}' was not found."
                            ),
                            context_label=f"downloading archive for '{repo.full_name}@{commit_sha}'",
                        )

                    content_length = response.headers.get("Content-Length")
                    if content_length and content_length.isdigit():
                        if int(content_length) > self._max_repo_size_bytes:
                            raise RepositoryTooLargeError(
                                f"Repository archive ({content_length} bytes) exceeds maximum limit of "
                                f"{self._max_repo_size_bytes} bytes."
                            )

                    total_bytes = 0
                    with archive_path.open("wb") as out_file:
                        async for chunk in response.aiter_bytes(chunk_size=65536):
                            total_bytes += len(chunk)
                            if total_bytes > self._max_repo_size_bytes:
                                raise RepositoryTooLargeError(
                                    f"Repository archive exceeds maximum limit of {self._max_repo_size_bytes} bytes."
                                )
                            out_file.write(chunk)

                    if total_bytes == 0:
                        raise UnsafeRepositoryContentError("Downloaded repository archive is empty.")
                    return total_bytes
            except httpx.TimeoutException as exc:
                raise GitHubNetworkError("Timed out while downloading repository archive.") from exc
            except httpx.RequestError as exc:
                raise GitHubNetworkError(f"Network error while downloading repository archive: {exc}") from exc

        raise GitHubNetworkError("Too many redirects while downloading repository archive.")

    def _create_controlled_workspace(self) -> Path:
        if self._workspace_base_dir is not None:
            base_dir = self._workspace_base_dir
        else:
            base_dir = Path(tempfile.gettempdir()) / "projectpulse_workspaces"
        base_dir.mkdir(parents=True, exist_ok=True)
        return Path(tempfile.mkdtemp(prefix="repo_", dir=base_dir)).resolve()

    @asynccontextmanager
    async def checkout_snapshot(
        self,
        *,
        repository_url: str,
        branch: str | None = None,
        commit_sha: str | None = None,
    ) -> AsyncIterator[RepositorySnapshot]:
        """Validate, resolve commit SHA, materialize immutable snapshot, and clean up on exit."""
        repo = parse_github_url(repository_url)
        resolved_branch = validate_branch_name(branch)
        pinned_sha: str | None = None
        if commit_sha is not None:
            cleaned_sha = commit_sha.strip().lower()
            if not _COMMIT_SHA_RE.match(cleaned_sha):
                raise InvalidRepositoryURLError(
                    "Invalid commit_sha. Expected a 40-character hexadecimal Git SHA."
                )
            pinned_sha = cleaned_sha

        workspace_root = self._create_controlled_workspace()
        archive_path = workspace_root / "snapshot.zip"
        extracted_dir = workspace_root / "repo"
        extracted_dir.mkdir(parents=True, exist_ok=True)

        try:
            async with httpx.AsyncClient(
                timeout=self._timeout_seconds,
                follow_redirects=False,
                transport=self._transport,
            ) as client:
                metadata = await self.fetch_repository_metadata(client, repo)
                resolved_sha = (
                    pinned_sha
                    if pinned_sha is not None
                    else await self.resolve_branch_commit(client, repo, resolved_branch)
                )
                archive_size_bytes = await self._download_commit_archive(
                    client,
                    repo,
                    resolved_sha,
                    archive_path,
                )

            extracted_size_bytes, file_count, python_file_count, relative_files = (
                _extract_zip_safely(
                    archive_path,
                    extracted_dir,
                    max_extracted_bytes=self._max_repo_size_bytes,
                    max_files=self._max_repo_files,
                )
            )
            archive_path.unlink(missing_ok=True)

            yield RepositorySnapshot(
                repository_url=repo.canonical_url,
                owner=metadata.owner,
                name=metadata.name,
                full_name=metadata.full_name,
                branch=resolved_branch,
                default_branch=metadata.default_branch,
                commit_sha=resolved_sha,
                description=metadata.description,
                primary_language=metadata.primary_language,
                reported_size_kb=metadata.reported_size_kb,
                archive_size_bytes=archive_size_bytes,
                extracted_size_bytes=extracted_size_bytes,
                file_count=file_count,
                python_file_count=python_file_count,
                relative_files=relative_files,
                workspace_path=extracted_dir,
            )
        finally:
            cleanup_workspace(workspace_root)
