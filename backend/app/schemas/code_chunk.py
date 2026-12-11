from typing import Literal

from pydantic import BaseModel, Field

ChunkType = Literal[
    "fastapi_route",
    "function",
    "method",
    "class",
    "module",
]

ASTNodeType = Literal[
    "FunctionDef",
    "AsyncFunctionDef",
    "ClassDef",
    "Module",
]


class ChunkRouteMetadataSchema(BaseModel):
    """FastAPI route metadata attached to route handler chunks."""

    http_methods: list[str]
    path: str
    router_name: str
    dependencies: list[str] = Field(default_factory=list)
    response_model: str | None = None
    status_code: str | None = None


class CodeChunkMetadataSchema(BaseModel):
    """Rich deterministic metadata attached to a code chunk for retrieval."""

    decorators: list[str] = Field(default_factory=list)
    signature: str | None = None
    docstring: str | None = None
    imports: list[str] = Field(default_factory=list)
    calls: list[str] = Field(default_factory=list)
    database_patterns: list[str] = Field(default_factory=list)
    authentication_patterns: list[str] = Field(default_factory=list)
    route: ChunkRouteMetadataSchema | None = None


class CodeChunkSchema(BaseModel):
    """Deterministic, line-traceable code chunk ready for indexing or embedding."""

    chunk_id: str
    repository_url: str
    commit_sha: str = Field(min_length=40, max_length=40)
    file_path: str
    symbol_name: str
    chunk_type: ChunkType
    ast_node_type: ASTNodeType
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    part_index: int = Field(default=0, ge=0)
    total_parts: int = Field(default=1, ge=1)
    line_count: int = Field(ge=1)
    char_count: int = Field(ge=1)
    source_sha256: str = Field(min_length=64, max_length=64)
    source_text: str = Field(min_length=1)
    enriched_text: str = Field(min_length=1)
    metadata: CodeChunkMetadataSchema


class ChunkingWarningSchema(BaseModel):
    """Non-fatal warning recorded during AST chunk generation."""

    file_path: str
    warning_type: Literal[
        "syntax_error",
        "encoding_error",
        "file_too_large",
        "empty_file",
        "missing_file",
        "manifest_parse_error",
    ]
    message: str
    line_number: int | None = Field(default=None, ge=1)


class RepositoryChunkingResult(BaseModel):
    """Complete deterministic chunking output for a commit-pinned repository snapshot."""

    repository_url: str
    owner: str
    name: str
    full_name: str
    branch: str
    commit_sha: str = Field(min_length=40, max_length=40)
    immutable_ref: str
    total_files_chunked: int = Field(ge=0)
    total_chunks: int = Field(ge=0)
    chunks: list[CodeChunkSchema] = Field(default_factory=list)
    warnings: list[ChunkingWarningSchema] = Field(default_factory=list)
    workspace_cleaned_up: bool
