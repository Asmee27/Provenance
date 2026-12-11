import {
  ArrowRight,
  ChevronDown,
  ChevronUp,
  FileText,
  FolderGit2,
  RefreshCw,
  ShieldAlert,
} from "lucide-react";
import { useState } from "react";

import { StatusBadge } from "../components/StatusBadge";
import { useAnalysis } from "../context/AnalysisContext";
import { formatBytes } from "../utils/validation";

export function AnalysisOverviewPage() {
  const {
    reportStatus,
    reportError,
    reportData,
    claimsStatus,
    claimsError,
    claimsData,
    repositoryStatus,
    repositoryError,
    repositoryData,
    retryClaimExtraction,
    retryRepositorySnapshot,
    setActiveTab,
  } = useAnalysis();

  const [showNormalizedText, setShowNormalizedText] = useState(false);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      <div className="alert alert-info">
        <ShieldAlert size={17} style={{ flexShrink: 0, marginTop: 1 }} />
        <div>
          <strong>Verification Engine Status:</strong> Report ingestion, claim
          extraction, and GitHub snapshot resolution are active. Code-to-claim
          verification (AST &amp; semantic retrieval) is scheduled for the next
          phase.
        </div>
      </div>

      <div className="two-col-grid">
        <section className="card">
          <div className="card-header">
            <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
              <FileText size={18} style={{ color: "var(--accent-primary)" }} />
              <div>
                <h2 className="card-title">Report &amp; Claim Processing</h2>
                <p className="card-description">
                  Phase 1 ingestion and Phase 2 claim extraction status.
                </p>
              </div>
            </div>
            <StatusBadge status={claimsStatus !== "idle" ? claimsStatus : reportStatus} />
          </div>

          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <div className="kv-grid">
              <div>
                <div className="kv-label">Report Parsing</div>
                <div className="kv-value">
                  <StatusBadge status={reportStatus} />
                </div>
              </div>
              <div>
                <div className="kv-label">Claim Extraction</div>
                <div className="kv-value">
                  <StatusBadge status={claimsStatus} />
                </div>
              </div>
              <div>
                <div className="kv-label">Document</div>
                <div className="kv-value">
                  {reportData?.filename ?? claimsData?.filename ?? "—"}
                </div>
              </div>
              <div>
                <div className="kv-label">Extracted Claims</div>
                <div className="kv-value">
                  {claimsData ? `${claimsData.total_claims} (Unverified)` : "—"}
                </div>
              </div>
              {reportData && (
                <>
                  <div>
                    <div className="kv-label">Size &amp; Segments</div>
                    <div className="kv-value">
                      {formatBytes(reportData.size_bytes)} · {reportData.total_segments}{" "}
                      segment(s)
                    </div>
                  </div>
                  <div>
                    <div className="kv-label">SHA-256</div>
                    <div className="kv-value mono" style={{ fontSize: 12 }}>
                      {reportData.sha256.slice(0, 16)}...
                    </div>
                  </div>
                </>
              )}
            </div>

            {reportError && (
              <div className="alert alert-danger" role="alert">
                {reportError}
              </div>
            )}

            {claimsError && (
              <div className="alert alert-danger" role="alert">
                {claimsError}
              </div>
            )}

            <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginTop: 4 }}>
              {claimsData && (
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  onClick={() => setActiveTab("claims")}
                >
                  Inspect Claims
                  <ArrowRight size={13} />
                </button>
              )}
              {claimsStatus === "error" && reportData && (
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => void retryClaimExtraction()}
                >
                  <RefreshCw size={13} />
                  Retry Claim Extraction
                </button>
              )}
              {reportData && (
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => setShowNormalizedText((v) => !v)}
                >
                  {showNormalizedText ? (
                    <>
                      <ChevronUp size={13} />
                      Hide Normalized Text
                    </>
                  ) : (
                    <>
                      <ChevronDown size={13} />
                      Preview Normalized Text
                    </>
                  )}
                </button>
              )}
            </div>

            {showNormalizedText && reportData && (
              <pre
                className="mono"
                style={{
                  margin: 0,
                  padding: 12,
                  borderRadius: "var(--radius-sm)",
                  background: "var(--bg-canvas)",
                  border: "1px solid var(--border-subtle)",
                  maxHeight: 220,
                  overflow: "auto",
                  fontSize: 12,
                  whiteSpace: "pre-wrap",
                }}
              >
                {reportData.normalized_text}
              </pre>
            )}
          </div>
        </section>

        <section className="card">
          <div className="card-header">
            <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
              <FolderGit2 size={18} style={{ color: "var(--accent-primary)" }} />
              <div>
                <h2 className="card-title">Repository Snapshot Processing</h2>
                <p className="card-description">
                  Phase 3 GitHub resolution and immutable snapshot status.
                </p>
              </div>
            </div>
            <StatusBadge status={repositoryStatus} />
          </div>

          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <div className="kv-grid">
              <div>
                <div className="kv-label">Repository</div>
                <div className="kv-value">
                  {repositoryData ? repositoryData.full_name : "—"}
                </div>
              </div>
              <div>
                <div className="kv-label">Branch</div>
                <div className="kv-value mono">
                  {repositoryData ? repositoryData.branch : "—"}
                </div>
              </div>
              <div>
                <div className="kv-label">Commit SHA</div>
                <div className="kv-value mono" style={{ fontSize: 12 }}>
                  {repositoryData ? repositoryData.commit_sha : "—"}
                </div>
              </div>
              <div>
                <div className="kv-label">Python / Total Files</div>
                <div className="kv-value">
                  {repositoryData
                    ? `${repositoryData.python_file_count} / ${repositoryData.file_count}`
                    : "—"}
                </div>
              </div>
            </div>

            {repositoryError && (
              <div className="alert alert-danger" role="alert">
                {repositoryError}
              </div>
            )}

            <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginTop: 4 }}>
              {repositoryData && (
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  onClick={() => setActiveTab("repository")}
                >
                  Inspect Snapshot
                  <ArrowRight size={13} />
                </button>
              )}
              {repositoryStatus === "error" && (
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => void retryRepositorySnapshot()}
                >
                  <RefreshCw size={13} />
                  Retry Snapshot
                </button>
              )}
              {!repositoryData && repositoryStatus === "idle" && (
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => setActiveTab("new-analysis")}
                >
                  Add Repository URL
                </button>
              )}
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}
