from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class RepositoryAnalyzeRequest(BaseModel):
    """Request payload accepting a repository URL/branch or Phase 3 snapshot metadata."""

    model_config = ConfigDict(extra="ignore")

    repository_url: str = Field(min_length=1, max_length=2048)
    branch: str | None = Field(default=None, max_length=255)
    commit_sha: str | None = Field(default=None, min_length=40, max_length=40)


class FunctionArgumentSchema(BaseModel):
    """Function or method parameter metadata extracted via AST."""

    name: str
    kind: Literal[
        "positional_only",
        "positional_or_keyword",
        "var_positional",
        "keyword_only",
        "var_keyword",
    ]
    annotation: str | None = None
    has_default: bool = False


class FunctionSymbolSchema(BaseModel):
    """Function or method definition with exact source lines for evidence citation."""

    symbol_id: str
    name: str
    qualified_name: str
    parent_class: str | None = None
    is_method: bool
    is_async: bool
    file_path: str
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    arguments: list[FunctionArgumentSchema] = Field(default_factory=list)
    return_annotation: str | None = None
    decorators: list[str] = Field(default_factory=list)
    docstring: str | None = None
    calls: list[str] = Field(default_factory=list)


class ClassSymbolSchema(BaseModel):
    """Class definition with base classes, methods, and exact source line range."""

    symbol_id: str
    name: str
    qualified_name: str
    file_path: str
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    bases: list[str] = Field(default_factory=list)
    decorators: list[str] = Field(default_factory=list)
    methods: list[str] = Field(default_factory=list)
    docstring: str | None = None


class ImportRecordSchema(BaseModel):
    """Static import statement discovered in a Python source file."""

    file_path: str
    line_number: int = Field(ge=1)
    module: str | None = None
    names: list[str] = Field(default_factory=list)
    is_relative: bool = False
    level: int = Field(default=0, ge=0)
    is_external: bool = False
    top_level_package: str | None = None


class DeclaredDependencySchema(BaseModel):
    """Dependency parsed statically from requirements or pyproject manifests."""

    name: str
    specifier: str | None = None
    source_file: str


class CallRelationshipSchema(BaseModel):
    """Statically identifiable function or method call relationship."""

    caller: str
    callee: str
    resolved_target: str | None = None
    target_file_path: str | None = None
    file_path: str
    line_number: int = Field(ge=1)


class FastAPIRouteSchema(BaseModel):
    """FastAPI or APIRouter route endpoint discovered via AST decorator inspection."""

    file_path: str
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    http_methods: list[str]
    path: str
    handler_name: str
    qualified_name: str
    is_async: bool
    router_name: str
    dependencies: list[str] = Field(default_factory=list)
    response_model: str | None = None
    status_code: str | None = None


class CodePatternSchema(BaseModel):
    """Detected database or authentication pattern with exact line citation."""

    category: Literal["database", "authentication"]
    pattern: str
    symbol: str
    file_path: str
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    detail: str


class TestFunctionSchema(BaseModel):
    """Discovered test function or TestCase test method."""

    name: str
    qualified_name: str
    file_path: str
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    is_async: bool
    framework_hints: list[str] = Field(default_factory=list)


class TestDiscoverySchema(BaseModel):
    """Summary of discovered test files, functions, and testing frameworks."""

    frameworks: list[str] = Field(default_factory=list)
    test_files: list[str] = Field(default_factory=list)
    test_functions: list[TestFunctionSchema] = Field(default_factory=list)


class AnalysisWarningSchema(BaseModel):
    """Non-fatal warning emitted when a file cannot be parsed or is skipped."""

    file_path: str
    warning_type: Literal[
        "syntax_error",
        "encoding_error",
        "file_too_large",
        "manifest_parse_error",
    ]
    message: str
    line_number: int | None = Field(default=None, ge=1)


class FileAnalysisStatsSchema(BaseModel):
    """File-level coverage metrics for the repository analysis run."""

    total_files_in_snapshot: int = Field(ge=0)
    python_files_found: int = Field(ge=0)
    python_files_analyzed: int = Field(ge=0)
    python_files_skipped: int = Field(ge=0)
    total_lines_of_code: int = Field(ge=0)


class SymbolCatalogSchema(BaseModel):
    """Container of all extracted Python classes and functions/methods."""

    classes: list[ClassSymbolSchema] = Field(default_factory=list)
    functions: list[FunctionSymbolSchema] = Field(default_factory=list)


class RepositoryAnalysisResponse(BaseModel):
    """Structured deterministic AST analysis results for a commit-pinned repository."""

    repository_url: str
    owner: str
    name: str
    full_name: str
    branch: str
    commit_sha: str = Field(min_length=40, max_length=40)
    immutable_ref: str
    file_stats: FileAnalysisStatsSchema
    symbols: SymbolCatalogSchema
    imports: list[ImportRecordSchema] = Field(default_factory=list)
    external_dependencies: list[str] = Field(default_factory=list)
    declared_dependencies: list[DeclaredDependencySchema] = Field(default_factory=list)
    call_relationships: list[CallRelationshipSchema] = Field(default_factory=list)
    fastapi_routes: list[FastAPIRouteSchema] = Field(default_factory=list)
    database_patterns: list[CodePatternSchema] = Field(default_factory=list)
    authentication_patterns: list[CodePatternSchema] = Field(default_factory=list)
    testing: TestDiscoverySchema
    warnings: list[AnalysisWarningSchema] = Field(default_factory=list)
    workspace_cleaned_up: bool
