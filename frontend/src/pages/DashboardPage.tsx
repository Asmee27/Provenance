import {
  ArrowRight,
  Clock,
  FileText,
  FolderGit2,
  GitCommitHorizontal,
  Layers,
  ShieldAlert,
} from "lucide-react";

import { StatusBadge } from "../components/StatusBadge";
import { useAnalysis } from "../context/AnalysisContext";

export function DashboardPage() {
  const {
    reportStatus,
    reportData,
    claimsStatus,
    claimsData,
    repositoryStatus,
    repositoryData,
    activities,
    setActiveTab,
  } = useAnalysis();

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
      <div className="alert alert-info">
        <ShieldAlert size={17} style={{ flexShrink: 0, marginTop: 1 }} />
        <div>
          <strong>Pre-Verification Workspace:</strong> ProjectPulse currently
          handles report ingestion (Phase 1), atomic claim extraction (Phase 2),
          and immutable GitHub snapshots (Phase 3). Automated AST and code
          verification (Phase 4) is not yet enabled, so extracted claims remain{" "}
          <strong>unverified</strong>.
        </div>
      </div>

      <section className="stats-grid" aria-label="Session metrics">
        <div className="stat-card">
          <div className="stat-label">
            <span>Report Segments</span>
            <FileText size={15} />
          </div>
          <div className="stat-value">
            {reportData ? reportData.total_segments : "—"}
          </div>
          <div className="stat-meta">
            {reportData
              ? `${reportData.filename} (${reportData.file_type.toUpperCase()})`
              : "No report parsed in current session"}
          </div>
        </div>

        <div className="stat-card">
          <div className="stat-label">
            <span>Extracted Claims</span>
            <Layers size={15} />
          </div>
          <div className="stat-value">
            {claimsData ? claimsData.total_claims : "—"}
          </div>
          <div className="stat-meta">
            {claimsData
              ? `Unverified · via ${claimsData.provider}/${claimsData.model}`
              : "Run claim extraction to populate"}
          </div>
        </div>

        <div className="stat-card">
          <div className="stat-label">
            <span>Repository Files</span>
            <FolderGit2 size={15} />
          </div>
          <div className="stat-value">
            {repositoryData ? repositoryData.file_count : "—"}
          </div>
          <div className="stat-meta">
            {repositoryData
              ? `${repositoryData.python_file_count} Python file(s)`
              : "No repository snapshot taken"}
          </div>
        </div>

        <div className="stat-card">
          <div className="stat-label">
            <span>Resolved Commit</span>
            <GitCommitHorizontal size={15} />
          </div>
          <div className="stat-value mono" style={{ fontSize: 18 }}>
            {repositoryData ? repositoryData.commit_sha.slice(0, 7) : "—"}
          </div>
          <div className="stat-meta">
            {repositoryData
              ? `${repositoryData.full_name} (${repositoryData.branch})`
              : "Awaiting GitHub branch resolution"}
          </div>
        </div>
      </section>

      <section className="card">
        <div className="card-header">
          <div>
            <h2 className="card-title">Verification Pipeline Progress</h2>
            <p className="card-description">
              Current stage status for the active workspace session.
            </p>
          </div>
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => setActiveTab("overview")}
          >
            View Overview
            <ArrowRight size={13} />
          </button>
        </div>

        <div className="pipeline-steps">
          <div className="pipeline-step">
            <div className="pipeline-step-head">
              <span>1. Report Ingestion</span>
              <StatusBadge status={reportStatus} />
            </div>
            <div style={{ fontSize: 12.5, color: "var(--text-secondary)" }}>
              PDF/DOCX validation, normalization, and page/paragraph mapping.
            </div>
          </div>

          <div className="pipeline-step">
            <div className="pipeline-step-head">
              <span>2. Claim Extraction</span>
              <StatusBadge status={claimsStatus} />
            </div>
            <div style={{ fontSize: 12.5, color: "var(--text-secondary)" }}>
              Atomic technical claim extraction with traceable source excerpts.
            </div>
          </div>

          <div className="pipeline-step">
            <div className="pipeline-step-head">
              <span>3. Repo Snapshot</span>
              <StatusBadge status={repositoryStatus} />
            </div>
            <div style={{ fontSize: 12.5, color: "var(--text-secondary)" }}>
              Public GitHub branch resolution to an immutable commit SHA.
            </div>
          </div>

          <div className="pipeline-step">
            <div className="pipeline-step-head">
              <span>4. Code Verification</span>
              <span className="badge badge-warning">Pending Phase 4</span>
            </div>
            <div style={{ fontSize: 12.5, color: "var(--text-secondary)" }}>
              Python AST &amp; semantic evidence verification not yet enabled.
            </div>
          </div>
        </div>
      </section>

      <section className="card">
        <div className="card-header">
          <div>
            <h2 className="card-title">Recent Session Activity</h2>
            <p className="card-description">
              Live log of ingestion, extraction, and snapshot runs in this session.
            </p>
          </div>
        </div>

        {activities.length === 0 ? (
          <div className="empty-state">
            <div className="empty-state-icon">
              <Clock size={20} />
            </div>
            <div style={{ fontWeight: 600, color: "var(--text-primary)" }}>
              No activity recorded yet
            </div>
            <p style={{ margin: "6px auto 16px", maxWidth: 420, fontSize: 13 }}>
              Upload a student project report and provide a public GitHub
              repository URL to begin inspecting claims and repository structure.
            </p>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => setActiveTab("new-analysis")}
            >
              Start New Analysis
            </button>
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            {activities.map((item) => (
              <div
                key={item.id}
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 12,
                  padding: "10px 12px",
                  borderRadius: "var(--radius-sm)",
                  border: "1px solid var(--border-subtle)",
                  background: "var(--bg-canvas)",
                }}
              >
                <div>
                  <div style={{ fontWeight: 600, fontSize: 13.5 }}>
                    {item.title}
                  </div>
                  <div style={{ fontSize: 12.5, color: "var(--text-secondary)" }}>
                    {item.detail}
                  </div>
                </div>
                <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                  <span
                    className={`badge ${
                      item.status === "completed" ? "badge-success" : "badge-danger"
                    }`}
                  >
                    {item.status === "completed" ? "Success" : "Error"}
                  </span>
                  <span className="mono" style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
                    {item.timestamp}
                  </span>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
