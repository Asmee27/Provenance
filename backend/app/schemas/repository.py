from pydantic import BaseModel, Field


class RepositorySnapshotRequest(BaseModel):
    """Request payload to validate, resolve, and snapshot a GitHub repository."""

    repository_url: str = Field(min_length=1, max_length=2048)
    branch: str | None = Field(default=None, max_length=255)


class RepositorySnapshotResponse(BaseModel):
    """Metadata produced from an immutable GitHub repository commit snapshot."""

    repository_url: str
    owner: str
    name: str
    full_name: str
    branch: str
    default_branch: str
    commit_sha: str = Field(min_length=40, max_length=40)
    immutable_ref: str
    description: str | None = None
    primary_language: str | None = None
    reported_size_kb: int = Field(ge=0)
    archive_size_bytes: int = Field(ge=0)
    extracted_size_bytes: int = Field(ge=0)
    file_count: int = Field(ge=0)
    python_file_count: int = Field(ge=0)
    sample_files: list[str] = Field(default_factory=list)
    workspace_cleaned_up: bool
