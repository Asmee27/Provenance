import ast
import re
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from app.schemas.code_analysis import (
    AnalysisWarningSchema,
    CallRelationshipSchema,
    ClassSymbolSchema,
    CodePatternSchema,
    DeclaredDependencySchema,
    FastAPIRouteSchema,
    FileAnalysisStatsSchema,
    FunctionArgumentSchema,
    FunctionSymbolSchema,
    ImportRecordSchema,
    RepositoryAnalysisResponse,
    SymbolCatalogSchema,
    TestDiscoverySchema,
    TestFunctionSchema,
)
from app.services.github_service import RepositorySnapshot

DEFAULT_MAX_ANALYSIS_FILE_BYTES = 1 * 1024 * 1024

_IGNORED_DIR_NAMES = {
    ".git",
    ".hg",
    ".svn",
    ".venv",
    "venv",
    "env",
    "__pycache__",
    "node_modules",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "site-packages",
    ".tox",
}

_FASTAPI_HTTP_DECORATORS = {
    "get": ["GET"],
    "post": ["POST"],
    "put": ["PUT"],
    "patch": ["PATCH"],
    "delete": ["DELETE"],
    "options": ["OPTIONS"],
    "head": ["HEAD"],
    "trace": ["TRACE"],
    "websocket": ["WEBSOCKET"],
}

_DB_DRIVER_MODULES = {
    "sqlalchemy",
    "psycopg",
    "psycopg2",
    "asyncpg",
    "sqlite3",
    "pymongo",
    "motor",
    "redis",
    "alembic",
    "sqlmodel",
    "tortoise",
    "peewee",
}

_DB_ORM_BASE_NAMES = {"Base", "DeclarativeBase", "SQLModel", "Model"}
_DB_ENGINE_OR_SESSION_CALLS = {
    "create_engine",
    "create_async_engine",
    "sessionmaker",
    "async_sessionmaker",
    "Session",
    "AsyncSession",
    "get_db",
    "get_session",
}
_DB_QUERY_CALLS = {"select", "insert", "update", "delete", "text"}
_DB_UNCONDITIONAL_ATTRS = {
    "scalars",
    "scalar_one_or_none",
    "scalar_one",
    "executescript",
}
_DB_CONTEXTUAL_ATTRS = {
    "query",
    "execute",
    "executemany",
    "commit",
    "rollback",
    "flush",
    "add",
    "refresh",
}
_DB_RECEIVER_NAMES = {
    "db",
    "_db",
    "session",
    "async_session",
    "db_session",
    "conn",
    "connection",
    "cur",
    "cursor",
    "tx",
    "transaction",
    "engine",
}
_DB_RECEIVER_SUFFIXES = ("_db", "_session", "_conn", "_cursor")

_AUTH_JWT_MODULES = {"jwt", "jose", "pyjwt"}
_AUTH_HASH_MODULES = {"passlib", "bcrypt", "argon2"}
_AUTH_SECURITY_CALLS = {
    "OAuth2PasswordBearer",
    "OAuth2PasswordRequestForm",
    "HTTPBearer",
    "HTTPBasic",
    "APIKeyHeader",
    "APIKeyCookie",
    "Security",
}
_AUTH_HASH_CALLS = {
    "CryptContext",
    "hashpw",
    "checkpw",
    "pbkdf2_hmac",
    "scrypt",
    "verify_password",
    "get_password_hash",
}
_AUTH_JWT_CALL_NAMES = {
    "create_access_token",
    "create_refresh_token",
    "verify_token",
    "decode_token",
}
_AUTH_KEYWORD_HINTS = ("auth", "token", "jwt", "current_user", "role", "permission")

_TEST_FRAMEWORK_MODULES = {
    "pytest": "pytest",
    "unittest": "unittest",
    "anyio": "anyio",
    "httpx": "httpx",
}

_REQ_LINE_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]+\])?\s*(.*)$")


def _safe_unparse(node: ast.AST | None) -> str | None:
    if node is None:
        return None
    try:
        return ast.unparse(node)
    except Exception:
        return None


def _expr_name(node: ast.AST | None) -> str | None:
    if node is None:
        return None
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _expr_name(node.value)
        return f"{base}.{node.attr}" if base else node.attr
    if isinstance(node, ast.Call):
        return _expr_name(node.func)
    return _safe_unparse(node)


def _extract_docstring_summary(node: ast.AST) -> str | None:
    if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
        return None
    doc = ast.get_docstring(node, clean=True)
    if not doc:
        return None
    return doc.strip()


def _parse_requirements_file(
    file_path: Path, rel_path: str
) -> tuple[list[DeclaredDependencySchema], list[AnalysisWarningSchema]]:
    deps: list[DeclaredDependencySchema] = []
    warnings: list[AnalysisWarningSchema] = []
    try:
        text = file_path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        warnings.append(
            AnalysisWarningSchema(
                file_path=rel_path,
                warning_type="manifest_parse_error",
                message=f"Could not read manifest: {exc}",
            )
        )
        return deps, warnings

    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or line.startswith(("-", "--", "git+", "http://", "https://")):
            continue
        line_no_marker = line.split(";", 1)[0].strip()
        match = _REQ_LINE_RE.match(line_no_marker)
        if match:
            name = match.group(1).strip()
            spec = match.group(2).strip() or None
            deps.append(
                DeclaredDependencySchema(
                    name=name,
                    specifier=spec,
                    source_file=rel_path,
                )
            )
    return deps, warnings


def _parse_pyproject_toml(
    file_path: Path, rel_path: str
) -> tuple[list[DeclaredDependencySchema], list[AnalysisWarningSchema]]:
    deps: list[DeclaredDependencySchema] = []
    warnings: list[AnalysisWarningSchema] = []
    try:
        data = tomllib.loads(file_path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        warnings.append(
            AnalysisWarningSchema(
                file_path=rel_path,
                warning_type="manifest_parse_error",
                message=f"Could not parse pyproject.toml: {exc}",
            )
        )
        return deps, warnings

    project_deps = data.get("project", {}).get("dependencies", [])
    if isinstance(project_deps, list):
        for entry in project_deps:
            if not isinstance(entry, str):
                continue
            cleaned = entry.split(";", 1)[0].strip()
            match = _REQ_LINE_RE.match(cleaned)
            if match:
                deps.append(
                    DeclaredDependencySchema(
                        name=match.group(1).strip(),
                        specifier=match.group(2).strip() or None,
                        source_file=rel_path,
                    )
                )

    poetry_deps = data.get("tool", {}).get("poetry", {}).get("dependencies", {})
    if isinstance(poetry_deps, dict):
        for pkg_name, pkg_spec in poetry_deps.items():
            if not isinstance(pkg_name, str) or pkg_name.lower() == "python":
                continue
            spec_str = pkg_spec if isinstance(pkg_spec, str) else None
            deps.append(
                DeclaredDependencySchema(
                    name=pkg_name.strip(),
                    specifier=spec_str,
                    source_file=rel_path,
                )
            )
    return deps, warnings


def _normalize_dep_key(name: str) -> str:
    return name.lower().replace("-", "_").split(".")[0]


def _extract_arguments(args: ast.arguments) -> list[FunctionArgumentSchema]:
    extracted: list[FunctionArgumentSchema] = []

    positional = [*args.posonlyargs, *args.args]
    num_pos = len(positional)
    num_defaults = len(args.defaults)
    first_default_idx = num_pos - num_defaults

    for idx, arg in enumerate(args.posonlyargs):
        extracted.append(
            FunctionArgumentSchema(
                name=arg.arg,
                kind="positional_only",
                annotation=_safe_unparse(arg.annotation),
                has_default=idx >= first_default_idx,
            )
        )

    offset = len(args.posonlyargs)
    for idx, arg in enumerate(args.args):
        extracted.append(
            FunctionArgumentSchema(
                name=arg.arg,
                kind="positional_or_keyword",
                annotation=_safe_unparse(arg.annotation),
                has_default=(offset + idx) >= first_default_idx,
            )
        )

    if args.vararg is not None:
        extracted.append(
            FunctionArgumentSchema(
                name=args.vararg.arg,
                kind="var_positional",
                annotation=_safe_unparse(args.vararg.annotation),
                has_default=False,
            )
        )

    for arg, default_val in zip(args.kwonlyargs, args.kw_defaults, strict=False):
        extracted.append(
            FunctionArgumentSchema(
                name=arg.arg,
                kind="keyword_only",
                annotation=_safe_unparse(arg.annotation),
                has_default=default_val is not None,
            )
        )

    if args.kwarg is not None:
        extracted.append(
            FunctionArgumentSchema(
                name=args.kwarg.arg,
                kind="var_keyword",
                annotation=_safe_unparse(args.kwarg.annotation),
                has_default=False,
            )
        )

    return extracted


def _extract_depends_calls(
    node: ast.AST,
    *,
    descend_into_defs: bool = True,
) -> list[tuple[str, int, int]]:
    depends: list[tuple[str, int, int]] = []

    def _visit(curr: ast.AST) -> None:
        if isinstance(curr, ast.Call):
            callee = _expr_name(curr.func) or ""
            leaf = callee.rsplit(".", 1)[-1]
            if leaf in {"Depends", "Security"} and curr.args:
                dep_name = _expr_name(curr.args[0])
                if dep_name:
                    depends.append(
                        (dep_name, curr.lineno, curr.end_lineno or curr.lineno)
                    )
        for child in ast.iter_child_nodes(curr):
            if not descend_into_defs and isinstance(
                child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
            ):
                continue
            _visit(child)

    for child in ast.iter_child_nodes(node):
        if not descend_into_defs and isinstance(
            child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
        ):
            continue
        _visit(child)

    return depends


def _is_db_receiver(callee: str) -> bool:
    if "." not in callee:
        return False
    receiver = callee.rsplit(".", 1)[0].rsplit(".", 1)[-1].lower()
    return receiver in _DB_RECEIVER_NAMES or receiver.endswith(_DB_RECEIVER_SUFFIXES)


def _dedupe_preserve_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _collect_direct_calls(node: ast.AST) -> list[tuple[str, int]]:
    """Collect (callee_name, line_number) within a scope without descending into inner defs."""
    calls: list[tuple[str, int]] = []

    def _visit(curr: ast.AST) -> None:
        if isinstance(curr, ast.Call):
            callee = _expr_name(curr.func)
            if callee:
                calls.append((callee, curr.lineno))
        for child in ast.iter_child_nodes(curr):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            _visit(child)

    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        _visit(child)

    return calls


@dataclass
class _ModuleExtractionResult:
    classes: list[ClassSymbolSchema] = field(default_factory=list)
    functions: list[FunctionSymbolSchema] = field(default_factory=list)
    imports: list[ImportRecordSchema] = field(default_factory=list)
    raw_calls: list[tuple[str, str, int]] = field(default_factory=list)  # (caller_qname, callee, line)
    routes: list[FastAPIRouteSchema] = field(default_factory=list)
    database_patterns: list[CodePatternSchema] = field(default_factory=list)
    authentication_patterns: list[CodePatternSchema] = field(default_factory=list)
    test_functions: list[TestFunctionSchema] = field(default_factory=list)
    test_frameworks: set[str] = field(default_factory=set)
    alias_map: dict[str, str] = field(default_factory=dict)


class _SingleFileAnalyzer:
    """Deterministic single-module AST extractor."""

    def __init__(
        self,
        *,
        rel_path: str,
        tree: ast.Module,
        local_top_packages: set[str],
    ) -> None:
        self.rel_path = rel_path
        self.tree = tree
        self.local_top_packages = local_top_packages
        self.res = _ModuleExtractionResult()
        self.fastapi_router_vars: set[str] = set()
        self.router_prefixes: dict[str, str] = {}
        self.router_dependencies: dict[str, list[str]] = {}
        self.has_fastapi_import = False
        self.has_db_import = False
        self.is_test_file = self._detect_is_test_file(rel_path)

    @staticmethod
    def _detect_is_test_file(rel_path: str) -> bool:
        name = PurePosixPath(rel_path).name.lower()
        return name.startswith("test_") or name.endswith("_test.py")

    def _is_external_package(self, top_pkg: str | None) -> bool:
        if not top_pkg:
            return False
        if top_pkg in sys.stdlib_module_names:
            return False
        if top_pkg in self.local_top_packages:
            return False
        return True

    def _record_import(self, node: ast.Import | ast.ImportFrom) -> None:
        if isinstance(node, ast.Import):
            names: list[str] = []
            for alias in node.names:
                names.append(alias.name)
                as_name = alias.asname or alias.name.split(".")[0]
                self.res.alias_map[as_name] = alias.name
                top_pkg = alias.name.split(".")[0]
                self._check_import_frameworks(top_pkg, alias.name, node.lineno)
                self.res.imports.append(
                    ImportRecordSchema(
                        file_path=self.rel_path,
                        line_number=node.lineno,
                        module=alias.name,
                        names=[alias.name],
                        is_relative=False,
                        level=0,
                        is_external=self._is_external_package(top_pkg),
                        top_level_package=top_pkg if self._is_external_package(top_pkg) else None,
                    )
                )
        else:
            module_name = node.module
            imported_names = [alias.name for alias in node.names]
            for alias in node.names:
                local_name = alias.asname or alias.name
                target = f"{module_name}.{alias.name}" if module_name else alias.name
                self.res.alias_map[local_name] = target

            is_relative = node.level > 0
            top_pkg = None if is_relative or not module_name else module_name.split(".")[0]
            if top_pkg:
                self._check_import_frameworks(top_pkg, module_name or "", node.lineno)
                if top_pkg == "fastapi" and "TestClient" in imported_names:
                    self.res.test_frameworks.add("fastapi.testclient")
                if top_pkg == "unittest" and "mock" in imported_names:
                    self.res.test_frameworks.add("unittest.mock")
            self.res.imports.append(
                ImportRecordSchema(
                    file_path=self.rel_path,
                    line_number=node.lineno,
                    module=module_name,
                    names=imported_names,
                    is_relative=is_relative,
                    level=node.level,
                    is_external=not is_relative and self._is_external_package(top_pkg),
                    top_level_package=(
                        top_pkg
                        if (not is_relative and self._is_external_package(top_pkg))
                        else None
                    ),
                )
            )

    def _check_import_frameworks(self, top_pkg: str, full_mod: str, lineno: int) -> None:
        if top_pkg == "fastapi":
            self.has_fastapi_import = True
        if top_pkg in _TEST_FRAMEWORK_MODULES:
            self.res.test_frameworks.add(_TEST_FRAMEWORK_MODULES[top_pkg])
        if full_mod.startswith("unittest.mock"):
            self.res.test_frameworks.add("unittest.mock")
        if full_mod.startswith("fastapi.testclient"):
            self.res.test_frameworks.add("fastapi.testclient")

        if top_pkg in _DB_DRIVER_MODULES:
            self.has_db_import = True
            self.res.database_patterns.append(
                CodePatternSchema(
                    category="database",
                    pattern="database_driver",
                    symbol=full_mod,
                    file_path=self.rel_path,
                    start_line=lineno,
                    end_line=lineno,
                    detail=f"Imports database library '{full_mod}'.",
                )
            )
        if top_pkg in _AUTH_JWT_MODULES:
            self.res.authentication_patterns.append(
                CodePatternSchema(
                    category="authentication",
                    pattern="jwt_auth",
                    symbol=full_mod,
                    file_path=self.rel_path,
                    start_line=lineno,
                    end_line=lineno,
                    detail=f"Imports JWT library '{full_mod}'.",
                )
            )
        if top_pkg in _AUTH_HASH_MODULES:
            self.res.authentication_patterns.append(
                CodePatternSchema(
                    category="authentication",
                    pattern="password_hashing",
                    symbol=full_mod,
                    file_path=self.rel_path,
                    start_line=lineno,
                    end_line=lineno,
                    detail=f"Imports password hashing library '{full_mod}'.",
                )
            )

    def _scan_router_assignments(self) -> None:
        for node in self.tree.body:
            if not isinstance(node, (ast.Assign, ast.AnnAssign)):
                continue
            value = node.value
            if not isinstance(value, ast.Call):
                continue
            callee = _expr_name(value.func) or ""
            leaf = callee.rsplit(".", 1)[-1]
            resolved = self.res.alias_map.get(callee, callee)
            if leaf in {"FastAPI", "APIRouter"} or resolved.startswith("fastapi."):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                prefix = ""
                router_deps: list[str] = []
                for kw in value.keywords:
                    if (
                        kw.arg == "prefix"
                        and isinstance(kw.value, ast.Constant)
                        and isinstance(kw.value.value, str)
                    ):
                        prefix = kw.value.value
                    elif kw.arg == "dependencies":
                        router_deps.extend(
                            dep_name for dep_name, _, _ in _extract_depends_calls(kw.value)
                        )
                for tgt in targets:
                    if isinstance(tgt, ast.Name):
                        self.fastapi_router_vars.add(tgt.id)
                        if prefix:
                            self.router_prefixes[tgt.id] = prefix
                        if router_deps:
                            self.router_dependencies[tgt.id] = _dedupe_preserve_order(router_deps)

    def _extract_fastapi_route(
        self,
        func_node: ast.FunctionDef | ast.AsyncFunctionDef,
        qualified_name: str,
    ) -> None:
        for dec in func_node.decorator_list:
            if not isinstance(dec, ast.Call) or not isinstance(dec.func, ast.Attribute):
                continue
            router_var = _expr_name(dec.func.value)
            method_attr = dec.func.attr.lower()
            if not router_var:
                continue

            is_known_router = router_var in self.fastapi_router_vars or (
                self.has_fastapi_import
                and (
                    router_var in {"app", "router", "api_router"}
                    or router_var.endswith("_router")
                )
            )
            if not is_known_router:
                continue

            http_methods: list[str] | None = None
            if method_attr in _FASTAPI_HTTP_DECORATORS:
                http_methods = _FASTAPI_HTTP_DECORATORS[method_attr]
            elif method_attr == "api_route":
                http_methods = ["GET"]
                for kw in dec.keywords:
                    if kw.arg == "methods" and isinstance(kw.value, (ast.List, ast.Tuple, ast.Set)):
                        parsed_methods = [
                            elt.value.upper()
                            for elt in kw.value.elts
                            if isinstance(elt, ast.Constant) and isinstance(elt.value, str)
                        ]
                        if parsed_methods:
                            http_methods = parsed_methods
            if http_methods is None:
                continue

            route_path = ""
            if dec.args and isinstance(dec.args[0], ast.Constant) and isinstance(dec.args[0].value, str):
                route_path = dec.args[0].value
            else:
                for kw in dec.keywords:
                    if kw.arg == "path" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                        route_path = kw.value.value
                        break

            prefix = self.router_prefixes.get(router_var, "")
            full_path = f"{prefix.rstrip('/')}/{route_path.lstrip('/')}" if prefix and route_path else (prefix or route_path or "/")
            if prefix and route_path == "/":
                full_path = prefix

            response_model: str | None = None
            status_code: str | None = None
            dec_deps: list[str] = list(self.router_dependencies.get(router_var, []))
            for kw in dec.keywords:
                if kw.arg == "response_model":
                    response_model = _safe_unparse(kw.value)
                elif kw.arg == "status_code":
                    status_code = _safe_unparse(kw.value)
                elif kw.arg == "dependencies":
                    dec_deps.extend(
                        dep_name for dep_name, _, _ in _extract_depends_calls(kw.value)
                    )

            param_deps = [dep_name for dep_name, _, _ in _extract_depends_calls(func_node.args)]
            all_deps = _dedupe_preserve_order([*dec_deps, *param_deps])

            self.res.routes.append(
                FastAPIRouteSchema(
                    file_path=self.rel_path,
                    start_line=func_node.lineno,
                    end_line=func_node.end_lineno or func_node.lineno,
                    http_methods=http_methods,
                    path=full_path,
                    handler_name=func_node.name,
                    qualified_name=qualified_name,
                    is_async=isinstance(func_node, ast.AsyncFunctionDef),
                    router_name=router_var,
                    dependencies=all_deps,
                    response_model=response_model,
                    status_code=status_code,
                )
            )

    def _scan_calls_for_patterns(
        self,
        calls: list[tuple[str, int]],
        scope_node: ast.AST,
    ) -> None:
        is_module_scope = isinstance(scope_node, ast.Module)
        for callee, line in calls:
            resolved = self.res.alias_map.get(callee, callee)
            leaf = callee.rsplit(".", 1)[-1]
            root = callee.split(".", 1)[0]

            if leaf in _DB_ENGINE_OR_SESSION_CALLS or resolved.endswith(
                (".create_engine", ".create_async_engine", ".sessionmaker")
            ):
                self.res.database_patterns.append(
                    CodePatternSchema(
                        category="database",
                        pattern="session_or_engine",
                        symbol=callee,
                        file_path=self.rel_path,
                        start_line=line,
                        end_line=line,
                        detail=f"Calls database session/engine primitive '{callee}'.",
                    )
                )
            elif (
                leaf in _DB_UNCONDITIONAL_ATTRS
                or (leaf in _DB_CONTEXTUAL_ATTRS and _is_db_receiver(callee))
                or (
                    (callee in _DB_QUERY_CALLS and (self.has_db_import or resolved.startswith(("sqlalchemy.", "sqlmodel."))))
                )
                or resolved.startswith("sqlalchemy.sql")
            ):
                self.res.database_patterns.append(
                    CodePatternSchema(
                        category="database",
                        pattern="query_or_transaction",
                        symbol=callee,
                        file_path=self.rel_path,
                        start_line=line,
                        end_line=line,
                        detail=f"Executes database query/transaction call '{callee}'.",
                    )
                )

            if (
                root in _AUTH_JWT_MODULES
                or resolved.split(".")[0] in _AUTH_JWT_MODULES
                or leaf in _AUTH_JWT_CALL_NAMES
            ):
                self.res.authentication_patterns.append(
                    CodePatternSchema(
                        category="authentication",
                        pattern="jwt_auth",
                        symbol=callee,
                        file_path=self.rel_path,
                        start_line=line,
                        end_line=line,
                        detail=f"Invokes JWT authentication call '{callee}'.",
                    )
                )
            elif leaf in _AUTH_SECURITY_CALLS:
                self.res.authentication_patterns.append(
                    CodePatternSchema(
                        category="authentication",
                        pattern="security_scheme",
                        symbol=callee,
                        file_path=self.rel_path,
                        start_line=line,
                        end_line=line,
                        detail=f"Uses FastAPI/HTTP security scheme '{callee}'.",
                    )
                )
            elif leaf in _AUTH_HASH_CALLS or root in _AUTH_HASH_MODULES:
                self.res.authentication_patterns.append(
                    CodePatternSchema(
                        category="authentication",
                        pattern="password_hashing",
                        symbol=callee,
                        file_path=self.rel_path,
                        start_line=line,
                        end_line=line,
                        detail=f"Uses password hashing call '{callee}'.",
                    )
                )
            elif leaf in {"Depends", "Security"}:
                pass  # Handled via dependency extraction below.

        for dep_name, dep_start_line, dep_end_line in _extract_depends_calls(
            scope_node,
            descend_into_defs=not is_module_scope,
        ):
            lower_dep = dep_name.lower()
            if any(hint in lower_dep for hint in ("db", "session")):
                self.res.database_patterns.append(
                    CodePatternSchema(
                        category="database",
                        pattern="session_dependency",
                        symbol=f"Depends({dep_name})",
                        file_path=self.rel_path,
                        start_line=dep_start_line,
                        end_line=dep_end_line,
                        detail=f"Injects database session via Depends({dep_name}).",
                    )
                )
            if any(hint in lower_dep for hint in _AUTH_KEYWORD_HINTS):
                self.res.authentication_patterns.append(
                    CodePatternSchema(
                        category="authentication",
                        pattern="auth_dependency",
                        symbol=f"Depends({dep_name})",
                        file_path=self.rel_path,
                        start_line=dep_start_line,
                        end_line=dep_end_line,
                        detail=f"Enforces auth dependency via Depends({dep_name}).",
                    )
                )

    def _visit_function(
        self,
        node: ast.FunctionDef | ast.AsyncFunctionDef,
        *,
        parent_class: str | None,
        scope_prefix: str | None,
    ) -> None:
        qualified_name = f"{scope_prefix}.{node.name}" if scope_prefix else node.name
        is_method = parent_class is not None
        decorators = [
            dec_str for dec in node.decorator_list if (dec_str := _safe_unparse(dec))
        ]
        direct_calls = _collect_direct_calls(node)
        call_names = _dedupe_preserve_order([callee for callee, _ in direct_calls])

        self.res.functions.append(
            FunctionSymbolSchema(
                symbol_id=f"{self.rel_path}::{qualified_name}:{node.lineno}",
                name=node.name,
                qualified_name=qualified_name,
                parent_class=parent_class,
                is_method=is_method,
                is_async=isinstance(node, ast.AsyncFunctionDef),
                file_path=self.rel_path,
                start_line=node.lineno,
                end_line=node.end_lineno or node.lineno,
                arguments=_extract_arguments(node.args),
                return_annotation=_safe_unparse(node.returns),
                decorators=decorators,
                docstring=_extract_docstring_summary(node),
                calls=call_names,
            )
        )

        for callee, line in direct_calls:
            self.res.raw_calls.append((qualified_name, callee, line))

        self._extract_fastapi_route(node, qualified_name)
        self._scan_calls_for_patterns(direct_calls, node)

        if self.is_test_file and node.name.startswith("test_"):
            hints = sorted(self.res.test_frameworks)
            if any("pytest" in d for d in decorators):
                if "pytest" not in hints:
                    hints.append("pytest")
            self.res.test_functions.append(
                TestFunctionSchema(
                    name=node.name,
                    qualified_name=qualified_name,
                    file_path=self.rel_path,
                    start_line=node.lineno,
                    end_line=node.end_lineno or node.lineno,
                    is_async=isinstance(node, ast.AsyncFunctionDef),
                    framework_hints=sorted(set(hints)),
                )
            )

        for child in node.body:
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self._visit_function(
                    child,
                    parent_class=None,
                    scope_prefix=qualified_name,
                )
            elif isinstance(child, ast.ClassDef):
                self._visit_class(child, scope_prefix=qualified_name)

    def _visit_class(
        self,
        node: ast.ClassDef,
        *,
        scope_prefix: str | None,
    ) -> None:
        qualified_name = f"{scope_prefix}.{node.name}" if scope_prefix else node.name
        bases = [base_str for base in node.bases if (base_str := _safe_unparse(base))]
        decorators = [
            dec_str for dec in node.decorator_list if (dec_str := _safe_unparse(dec))
        ]
        methods: list[str] = []

        has_tablename = False
        has_mapped_column = False
        for stmt in node.body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                methods.append(stmt.name)
                self._visit_function(
                    stmt,
                    parent_class=qualified_name,
                    scope_prefix=qualified_name,
                )
            elif isinstance(stmt, ast.ClassDef):
                self._visit_class(stmt, scope_prefix=qualified_name)
            elif isinstance(stmt, ast.Assign):
                for tgt in stmt.targets:
                    if isinstance(tgt, ast.Name) and tgt.id == "__tablename__":
                        has_tablename = True
                if isinstance(stmt.value, ast.Call):
                    c_name = _expr_name(stmt.value.func) or ""
                    if c_name.rsplit(".", 1)[-1] in {"Column", "mapped_column", "relationship"}:
                        has_mapped_column = True
            elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.value, ast.Call):
                c_name = _expr_name(stmt.value.func) or ""
                if c_name.rsplit(".", 1)[-1] in {"Column", "mapped_column", "relationship"}:
                    has_mapped_column = True

        base_leaves = {b.rsplit(".", 1)[-1] for b in bases}
        if has_tablename or has_mapped_column or bool(base_leaves & _DB_ORM_BASE_NAMES):
            self.res.database_patterns.append(
                CodePatternSchema(
                    category="database",
                    pattern="orm_model",
                    symbol=qualified_name,
                    file_path=self.rel_path,
                    start_line=node.lineno,
                    end_line=node.end_lineno or node.lineno,
                    detail=f"Defines database ORM model class '{qualified_name}'.",
                )
            )

        if "TestCase" in base_leaves:
            self.res.test_frameworks.add("unittest")

        self.res.classes.append(
            ClassSymbolSchema(
                symbol_id=f"{self.rel_path}::{qualified_name}:{node.lineno}",
                name=node.name,
                qualified_name=qualified_name,
                file_path=self.rel_path,
                start_line=node.lineno,
                end_line=node.end_lineno or node.lineno,
                bases=bases,
                decorators=decorators,
                methods=methods,
                docstring=_extract_docstring_summary(node),
            )
        )

    def analyze(self) -> _ModuleExtractionResult:
        for node in ast.walk(self.tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                self._record_import(node)

        self._scan_router_assignments()

        module_calls = _collect_direct_calls(self.tree)
        for callee, line in module_calls:
            self.res.raw_calls.append(("<module>", callee, line))
        self._scan_calls_for_patterns(module_calls, self.tree)

        for node in self.tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self._visit_function(node, parent_class=None, scope_prefix=None)
            elif isinstance(node, ast.ClassDef):
                self._visit_class(node, scope_prefix=None)

        return self.res


def _discover_local_packages(workspace_path: Path) -> set[str]:
    packages: set[str] = set()
    for root in (workspace_path, workspace_path / "src", workspace_path / "backend"):
        if not root.is_dir():
            continue
        for child in root.iterdir():
            if child.name in _IGNORED_DIR_NAMES:
                continue
            if child.is_dir():
                if (child / "__init__.py").is_file() or any(
                    not any(part in _IGNORED_DIR_NAMES for part in p.relative_to(child).parts[:-1])
                    for p in child.rglob("*.py")
                ):
                    packages.add(child.name)
            elif child.is_file() and child.suffix == ".py" and child.stem != "__init__":
                packages.add(child.stem)
    return packages


def _path_to_module_name(rel_path: str) -> str:
    posix = PurePosixPath(rel_path)
    parts = list(posix.parts)
    if parts and parts[0] in {"src", "backend"}:
        parts = parts[1:]
    if not parts:
        return ""
    if parts[-1] == "__init__.py":
        parts = parts[:-1]
    elif parts[-1].endswith(".py"):
        parts[-1] = parts[-1][:-3]
    return ".".join(parts)


class PythonASTAnalyzer:
    """Deterministic static Python analyzer operating on an extracted repository snapshot."""

    def __init__(
        self,
        *,
        max_file_bytes: int = DEFAULT_MAX_ANALYSIS_FILE_BYTES,
    ) -> None:
        self._max_file_bytes = max_file_bytes

    def analyze_workspace(
        self,
        workspace_path: Path,
        *,
        snapshot: RepositorySnapshot,
    ) -> RepositoryAnalysisResponse:
        """Scan Python files and manifests inside workspace_path without executing any code."""
        workspace_resolved = workspace_path.resolve()
        local_packages = _discover_local_packages(workspace_resolved)

        all_classes: list[ClassSymbolSchema] = []
        all_functions: list[FunctionSymbolSchema] = []
        all_imports: list[ImportRecordSchema] = []
        all_routes: list[FastAPIRouteSchema] = []
        all_db_patterns: list[CodePatternSchema] = []
        all_auth_patterns: list[CodePatternSchema] = []
        all_test_functions: list[TestFunctionSchema] = []
        test_files: list[str] = []
        test_frameworks: set[str] = set()
        declared_deps: list[DeclaredDependencySchema] = []
        warnings: list[AnalysisWarningSchema] = []

        per_file_results: list[tuple[str, _ModuleExtractionResult]] = []
        module_symbol_index: dict[str, tuple[str, str]] = {}
        file_symbol_index: dict[str, dict[str, str]] = {}

        python_files: list[tuple[str, Path]] = []
        total_files_count = 0

        for path in sorted(workspace_resolved.rglob("*")):
            if not path.is_file():
                continue
            rel_posix = path.relative_to(workspace_resolved).as_posix()
            parts = PurePosixPath(rel_posix).parts
            if any(part in _IGNORED_DIR_NAMES for part in parts[:-1]):
                continue
            total_files_count += 1

            lower_name = path.name.lower()
            if path.suffix.lower() == ".py":
                python_files.append((rel_posix, path))
            elif lower_name.startswith("requirements") and lower_name.endswith(".txt"):
                deps, manifest_warnings = _parse_requirements_file(path, rel_posix)
                declared_deps.extend(deps)
                warnings.extend(manifest_warnings)
            elif lower_name == "pyproject.toml":
                deps, manifest_warnings = _parse_pyproject_toml(path, rel_posix)
                declared_deps.extend(deps)
                warnings.extend(manifest_warnings)

        analyzed_count = 0
        skipped_count = 0
        total_loc = 0

        for rel_path, abs_path in python_files:
            try:
                file_size = abs_path.stat().st_size
            except OSError as exc:
                skipped_count += 1
                warnings.append(
                    AnalysisWarningSchema(
                        file_path=rel_path,
                        warning_type="encoding_error",
                        message=f"Could not stat file: {exc}",
                    )
                )
                continue

            if file_size > self._max_file_bytes:
                skipped_count += 1
                warnings.append(
                    AnalysisWarningSchema(
                        file_path=rel_path,
                        warning_type="file_too_large",
                        message=(
                            f"Skipped file ({file_size} bytes) exceeding analysis limit of "
                            f"{self._max_file_bytes} bytes."
                        ),
                    )
                )
                continue

            try:
                source = abs_path.read_bytes().decode("utf-8-sig")
            except (UnicodeDecodeError, OSError) as exc:
                skipped_count += 1
                warnings.append(
                    AnalysisWarningSchema(
                        file_path=rel_path,
                        warning_type="encoding_error",
                        message=f"Unable to decode file as UTF-8: {exc}",
                    )
                )
                continue

            try:
                tree = ast.parse(source, filename=rel_path)
            except (SyntaxError, IndentationError, TabError, RecursionError, ValueError) as exc:
                skipped_count += 1
                warnings.append(
                    AnalysisWarningSchema(
                        file_path=rel_path,
                        warning_type="syntax_error",
                        message=str(exc),
                        line_number=getattr(exc, "lineno", None),
                    )
                )
                continue

            analyzed_count += 1
            total_loc += len(source.splitlines())

            extractor = _SingleFileAnalyzer(
                rel_path=rel_path,
                tree=tree,
                local_top_packages=local_packages,
            )
            mod_res = extractor.analyze()
            per_file_results.append((rel_path, mod_res))

            all_classes.extend(mod_res.classes)
            all_functions.extend(mod_res.functions)
            all_imports.extend(mod_res.imports)
            all_routes.extend(mod_res.routes)
            all_db_patterns.extend(mod_res.database_patterns)
            all_auth_patterns.extend(mod_res.authentication_patterns)
            all_test_functions.extend(mod_res.test_functions)
            test_frameworks.update(mod_res.test_frameworks)

            if extractor.is_test_file or mod_res.test_functions:
                test_files.append(rel_path)

            mod_name = _path_to_module_name(rel_path)
            local_map: dict[str, str] = {}
            for cls in mod_res.classes:
                local_map[cls.qualified_name] = cls.qualified_name
                if mod_name:
                    module_symbol_index[f"{mod_name}.{cls.qualified_name}"] = (
                        cls.qualified_name,
                        rel_path,
                    )
            for fn in mod_res.functions:
                local_map[fn.qualified_name] = fn.qualified_name
                if mod_name:
                    module_symbol_index[f"{mod_name}.{fn.qualified_name}"] = (
                        fn.qualified_name,
                        rel_path,
                    )
            file_symbol_index[rel_path] = local_map

        call_relationships: list[CallRelationshipSchema] = []
        for rel_path, mod_res in per_file_results:
            local_map = file_symbol_index.get(rel_path, {})
            for caller_qname, callee, line in mod_res.raw_calls:
                resolved_target: str | None = None
                target_file: str | None = None

                if callee in local_map:
                    resolved_target = local_map[callee]
                    target_file = rel_path
                elif callee.startswith("self.") and "." in caller_qname:
                    owner_cls = caller_qname.rsplit(".", 1)[0]
                    candidate = f"{owner_cls}.{callee[5:]}"
                    if candidate in local_map:
                        resolved_target = local_map[candidate]
                        target_file = rel_path
                else:
                    aliased = mod_res.alias_map.get(callee)
                    if not aliased and "." in callee:
                        head, tail = callee.split(".", 1)
                        if head in mod_res.alias_map:
                            aliased = f"{mod_res.alias_map[head]}.{tail}"
                    if aliased and aliased in module_symbol_index:
                        resolved_target, target_file = module_symbol_index[aliased]
                    elif aliased:
                        resolved_target = aliased

                call_relationships.append(
                    CallRelationshipSchema(
                        caller=caller_qname,
                        callee=callee,
                        resolved_target=resolved_target,
                        target_file_path=target_file,
                        file_path=rel_path,
                        line_number=line,
                    )
                )

        ext_deps_set: set[str] = set()
        for imp in all_imports:
            if imp.is_external and imp.top_level_package:
                ext_deps_set.add(imp.top_level_package)
        for dep in declared_deps:
            ext_deps_set.add(_normalize_dep_key(dep.name))
            if _normalize_dep_key(dep.name) in {"pytest", "pytest_asyncio"}:
                test_frameworks.add("pytest")

        return RepositoryAnalysisResponse(
            repository_url=snapshot.repository_url,
            owner=snapshot.owner,
            name=snapshot.name,
            full_name=snapshot.full_name,
            branch=snapshot.branch,
            commit_sha=snapshot.commit_sha,
            immutable_ref=f"{snapshot.full_name}@{snapshot.commit_sha}",
            file_stats=FileAnalysisStatsSchema(
                total_files_in_snapshot=max(snapshot.file_count, total_files_count),
                python_files_found=len(python_files),
                python_files_analyzed=analyzed_count,
                python_files_skipped=skipped_count,
                total_lines_of_code=total_loc,
            ),
            symbols=SymbolCatalogSchema(
                classes=all_classes,
                functions=all_functions,
            ),
            imports=all_imports,
            external_dependencies=sorted(ext_deps_set),
            declared_dependencies=declared_deps,
            call_relationships=call_relationships,
            fastapi_routes=all_routes,
            database_patterns=all_db_patterns,
            authentication_patterns=all_auth_patterns,
            testing=TestDiscoverySchema(
                frameworks=sorted(test_frameworks),
                test_files=sorted(set(test_files)),
                test_functions=all_test_functions,
            ),
            warnings=warnings,
            workspace_cleaned_up=False,
        )
