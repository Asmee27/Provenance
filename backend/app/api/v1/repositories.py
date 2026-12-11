from fastapi import APIRouter, Depends, HTTPException, status

from app.config import settings
from app.schemas.code_analysis import (
    RepositoryAnalysisResponse,
    RepositoryAnalyzeRequest,
)
from app.schemas.repository import (
    RepositorySnapshotRequest,
    RepositorySnapshotResponse,
)
from app.services.ast_analyzer import PythonASTAnalyzer
from app.services.github_service import (
    BranchNotFoundError,
    GitHubIntegrationError,
    GitHubNetworkError,
    GitHubRateLimitError,
    GitHubService,
    InvalidBranchNameError,
    InvalidRepositoryURLError,
    PrivateRepositoryError,
    RepositoryAccessDeniedError,
    RepositoryNotFoundError,
    RepositoryTooLargeError,
    UnsafeRepositoryContentError,
)

router = APIRouter(prefix="/repositories", tags=["repositories"])

_MAX_SAMPLE_FILES = 50


def get_github_service() -> GitHubService:
    """Provide a GitHubService configured from application settings."""
    return GitHubService.from_settings()


def get_ast_analyzer() -> PythonASTAnalyzer:
    """Provide a deterministic PythonASTAnalyzer configured from settings."""
    return PythonASTAnalyzer(max_file_bytes=settings.max_analysis_file_bytes)


def _to_http_exception(exc: GitHubIntegrationError) -> HTTPException:
    if isinstance(exc, (InvalidRepositoryURLError, InvalidBranchNameError)):
        return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    if isinstance(exc, (RepositoryNotFoundError, BranchNotFoundError)):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, (PrivateRepositoryError, RepositoryAccessDeniedError)):
        return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    if isinstance(exc, GitHubRateLimitError):
        return HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc))
    if isinstance(exc, RepositoryTooLargeError):
        return HTTPException(status_code=status.HTTP_413_CONTENT_TOO_LARGE, detail=str(exc))
    if isinstance(exc, UnsafeRepositoryContentError):
        return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc))
    if isinstance(exc, GitHubNetworkError):
        return HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))
    return HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc))


@router.post(
    "/snapshot",
    response_model=RepositorySnapshotResponse,
    status_code=status.HTTP_200_OK,
    summary="Validate a GitHub repository URL, resolve commit SHA, and inspect an immutable snapshot",
)
async def create_repository_snapshot(
    payload: RepositorySnapshotRequest,
    github_service: GitHubService = Depends(get_github_service),
) -> RepositorySnapshotResponse:
    """Resolve branch to commit SHA, extract snapshot in a temporary workspace, and clean up."""
    workspace_path = None
    try:
        async with github_service.checkout_snapshot(
            repository_url=payload.repository_url,
            branch=payload.branch,
        ) as snapshot:
            workspace_path = snapshot.workspace_path
            response = RepositorySnapshotResponse(
                repository_url=snapshot.repository_url,
                owner=snapshot.owner,
                name=snapshot.name,
                full_name=snapshot.full_name,
                branch=snapshot.branch,
                default_branch=snapshot.default_branch,
                commit_sha=snapshot.commit_sha,
                immutable_ref=f"{snapshot.full_name}@{snapshot.commit_sha}",
                description=snapshot.description,
                primary_language=snapshot.primary_language,
                reported_size_kb=snapshot.reported_size_kb,
                archive_size_bytes=snapshot.archive_size_bytes,
                extracted_size_bytes=snapshot.extracted_size_bytes,
                file_count=snapshot.file_count,
                python_file_count=snapshot.python_file_count,
                sample_files=snapshot.relative_files[:_MAX_SAMPLE_FILES],
                workspace_cleaned_up=False,
            )
    except GitHubIntegrationError as exc:
        raise _to_http_exception(exc) from exc

    cleaned_up = workspace_path is not None and not workspace_path.parent.exists()
    return response.model_copy(update={"workspace_cleaned_up": cleaned_up})


@router.post(
    "/analyze",
    response_model=RepositoryAnalysisResponse,
    status_code=status.HTTP_200_OK,
    summary="Analyze Python files in a GitHub repository snapshot using static AST inspection",
)
async def analyze_repository(
    payload: RepositoryAnalyzeRequest,
    github_service: GitHubService = Depends(get_github_service),
    analyzer: PythonASTAnalyzer = Depends(get_ast_analyzer),
) -> RepositoryAnalysisResponse:
    """Check out an immutable commit snapshot and extract Python AST facts without executing code."""
    workspace_path = None
    try:
        async with github_service.checkout_snapshot(
            repository_url=payload.repository_url,
            branch=payload.branch,
            commit_sha=payload.commit_sha,
        ) as snapshot:
            workspace_path = snapshot.workspace_path
            result = analyzer.analyze_workspace(
                snapshot.workspace_path,
                snapshot=snapshot,
            )
    except GitHubIntegrationError as exc:
        raise _to_http_exception(exc) from exc

    cleaned_up = workspace_path is not None and not workspace_path.parent.exists()
    return result.model_copy(update={"workspace_cleaned_up": cleaned_up})
