import {
  AlertCircle,
  Check,
  Copy,
  ExternalLink,
  FolderGit2,
  GitBranch,
  Loader2,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";
import { useMemo, useState } from "react";

import { useAnalysis } from "../context/AnalysisContext";
import { formatBytes } from "../utils/validation";

export function RepositorySnapshotPage() {
  const {
    repositoryStatus,
    repositoryError,
    repositoryData,
    retryRepositorySnapshot,
    setActiveTab,
  } = useAnalysis();

  const [copiedSha, setCopiedSha] = useState(false);
  const [fileFilter, setFileFilter] = useState("");

  const filteredFiles = useMemo(() => {
    const files = repositoryData?.sample_files ?? [];
    const q = fileFilter.trim().toLowerCase();
    if (!q) {
      return files;
    }
    return files.filter((f) => f.toLowerCase().includes(q));
  }, [fileFilter, repositoryData]);

  const handleCopySha = async () => {
    if (!repositoryData) {
      return;
    }
    try {
      await navigator.clipboard.writeText(repositoryData.commit_sha);
      setCopiedSha(true);
      window.setTimeout(() => setCopiedSha(false), 1800);
    } catch {
      // Clipboard may be unavailable in restricted contexts.
    }
  };

  if (repositoryStatus === "running") {
    return (
      <div className="card empty-state">
        <Loader2 size={28} className="spin" style={{ color: "var(--accent-primary)" }} />
        <h2 style={{ margin: "12px 0 6px", fontSize: 16 }}>
          Resolving GitHub Repository Snapshot
        </h2>
        <p style={{ margin: 0, fontSize: 13 }}>
          Validating URL, resolving commit SHA, and verifying archive contents...
        </p>
      </div>
    );
  }

  if (repositoryStatus === "error") {
    return (
      <div className="card" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <div className="alert alert-danger" role="alert">
          <AlertCircle size={18} style={{ flexShrink: 0, marginTop: 1 }} />
          <div>
            <strong>Repository Snapshot Failed:</strong> {repositoryError}
          </div>
        </div>
        <div style={{ display: "flex", gap: 10 }}>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => void retryRepositorySnapshot()}
          >
            <RefreshCw size={14} />
            Retry Snapshot
          </button>
          <button
            type="button"
            className="btn"
            onClick={() => setActiveTab("new-analysis")}
          >
            Edit Repository Input
          </button>
        </div>
      </div>
    );
  }

  if (!repositoryData) {
    return (
      <div className="card empty-state">
        <div className="empty-state-icon">
          <FolderGit2 size={20} />
        </div>
        <div style={{ fontWeight: 600, color: "var(--text-primary)" }}>
          No repository snapshot captured yet
        </div>
        <p style={{ margin: "6px auto 16px", maxWidth: 440, fontSize: 13 }}>
          Provide a public GitHub repository URL in New Analysis to resolve the
          exact commit SHA and inspect snapshot metadata.
        </p>
        <button
          type="button"
          className="btn btn-primary"
          onClick={() => setActiveTab("new-analysis")}
        >
          Connect Repository
        </button>
      </div>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      <section className="card">
        <div className="card-header">
          <div>
            <h2 className="card-title">{repositoryData.full_name}</h2>
            <p className="card-description">
              {repositoryData.description || "No repository description provided."}
            </p>
          </div>
          <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
            {repositoryData.workspace_cleaned_up && (
              <span className="badge badge-success">
                <ShieldCheck size={12} />
                Workspace Cleaned Up
              </span>
            )}
            <a
              href={repositoryData.repository_url}
              target="_blank"
              rel="noreferrer"
              className="btn btn-sm"
            >
              Open on GitHub
              <ExternalLink size={12} />
            </a>
          </div>
        </div>

        <div className="kv-grid">
          <div>
            <div className="kv-label">Owner / Repository</div>
            <div className="kv-value">
              {repositoryData.owner} / {repositoryData.name}
            </div>
          </div>

          <div>
            <div className="kv-label">Branch (Default Branch)</div>
            <div className="kv-value" style={{ display: "flex", alignItems: "center", gap: 6 }}>
              <GitBranch size={14} />
              <span className="mono">{repositoryData.branch}</span>
              <span style={{ color: "var(--text-muted)", fontSize: 12 }}>
                (default: {repositoryData.default_branch})
              </span>
            </div>
          </div>

          <div>
            <div className="kv-label">Resolved Commit SHA</div>
            <div
              className="kv-value mono"
              style={{ display: "flex", alignItems: "center", gap: 8 }}
            >
              <span>{repositoryData.commit_sha}</span>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => void handleCopySha()}
                aria-label="Copy commit SHA"
              >
                {copiedSha ? <Check size={12} /> : <Copy size={12} />}
              </button>
            </div>
          </div>

          <div>
            <div className="kv-label">Immutable Snapshot Ref</div>
            <div className="kv-value mono">{repositoryData.immutable_ref}</div>
          </div>

          <div>
            <div className="kv-label">Primary Language</div>
            <div className="kv-value">
              {repositoryData.primary_language || "Not detected"}
            </div>
          </div>

          <div>
            <div className="kv-label">Snapshot Statistics</div>
            <div className="kv-value">
              {repositoryData.file_count} files ({repositoryData.python_file_count}{" "}
              Python) · {formatBytes(repositoryData.extracted_size_bytes)} extracted
              ({formatBytes(repositoryData.archive_size_bytes)} archive)
            </div>
          </div>
        </div>
      </section>

      <section className="card">
        <div className="card-header">
          <div>
            <h2 className="card-title">
              Snapshot File Sample ({repositoryData.sample_files.length} shown of{" "}
              {repositoryData.file_count})
            </h2>
            <p className="card-description">
              Relative paths extracted inside the isolated temporary workspace.
            </p>
          </div>
          <input
            type="search"
            className="text-input"
            style={{ maxWidth: 240 }}
            placeholder="Filter files..."
            aria-label="Filter repository files"
            value={fileFilter}
            onChange={(e) => setFileFilter(e.target.value)}
          />
        </div>

        {filteredFiles.length === 0 ? (
          <div className="empty-state" style={{ padding: "24px 16px" }}>
            No matching files in snapshot sample.
          </div>
        ) : (
          <ul className="file-list">
            {filteredFiles.map((filePath) => {
              const isPython = filePath.toLowerCase().endsWith(".py");
              return (
                <li key={filePath} className="file-list-item">
                  <span>{filePath}</span>
                  {isPython && <span className="badge badge-accent">Python</span>}
                </li>
              );
            })}
          </ul>
        )}
      </section>
    </div>
  );
}
