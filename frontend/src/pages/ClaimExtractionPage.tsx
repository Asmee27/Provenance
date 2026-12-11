import {
  AlertCircle,
  BookOpen,
  FileSearch,
  Loader2,
  RefreshCw,
  ShieldAlert,
} from "lucide-react";
import { useMemo, useState } from "react";

import { useAnalysis } from "../context/AnalysisContext";
import type { ClaimCategory } from "../types/api";

const CATEGORY_LABELS: Record<ClaimCategory, string> = {
  technology: "Technology",
  framework: "Framework",
  api: "API",
  database: "Database",
  authentication: "Authentication",
  algorithm: "Algorithm",
  feature: "Feature",
  testing: "Testing",
};

export function ClaimExtractionPage() {
  const {
    reportData,
    claimsStatus,
    claimsError,
    claimsData,
    retryClaimExtraction,
    setActiveTab,
  } = useAnalysis();

  const [selectedCategory, setSelectedCategory] = useState<string>("all");
  const [searchQuery, setSearchQuery] = useState("");

  const categoryCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const claim of claimsData?.claims ?? []) {
      counts[claim.category] = (counts[claim.category] ?? 0) + 1;
    }
    return counts;
  }, [claimsData]);

  const filteredClaims = useMemo(() => {
    const claims = claimsData?.claims ?? [];
    const query = searchQuery.trim().toLowerCase();
    return claims.filter((claim) => {
      if (selectedCategory !== "all" && claim.category !== selectedCategory) {
        return false;
      }
      if (!query) {
        return true;
      }
      const inText = claim.claim_text.toLowerCase().includes(query);
      const inSource = claim.source.source_text.toLowerCase().includes(query);
      const inTech = claim.technologies.some((t) =>
        t.toLowerCase().includes(query)
      );
      return inText || inSource || inTech;
    });
  }, [claimsData, searchQuery, selectedCategory]);

  if (claimsStatus === "running") {
    return (
      <div className="card empty-state">
        <Loader2 size={28} className="spin" style={{ color: "var(--accent-primary)" }} />
        <h2 style={{ margin: "12px 0 6px", fontSize: 16 }}>
          Extracting Atomic Technical Claims
        </h2>
        <p style={{ margin: 0, fontSize: 13 }}>
          Analyzing normalized report segments and mapping supporting source text...
        </p>
      </div>
    );
  }

  if (claimsStatus === "error") {
    return (
      <div className="card" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <div className="alert alert-danger" role="alert">
          <AlertCircle size={18} style={{ flexShrink: 0, marginTop: 1 }} />
          <div>
            <strong>Claim Extraction Failed:</strong> {claimsError}
          </div>
        </div>
        <div style={{ display: "flex", gap: 10 }}>
          {reportData && (
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => void retryClaimExtraction()}
            >
              <RefreshCw size={14} />
              Retry Claim Extraction
            </button>
          )}
          <button
            type="button"
            className="btn"
            onClick={() => setActiveTab("new-analysis")}
          >
            Back to New Analysis
          </button>
        </div>
      </div>
    );
  }

  if (!claimsData) {
    return (
      <div className="card empty-state">
        <div className="empty-state-icon">
          <FileSearch size={20} />
        </div>
        <div style={{ fontWeight: 600, color: "var(--text-primary)" }}>
          No extracted claims yet
        </div>
        <p style={{ margin: "6px auto 16px", maxWidth: 440, fontSize: 13 }}>
          Upload a PDF or DOCX report in New Analysis to extract atomic
          technical implementation claims with page and paragraph traceability.
        </p>
        <button
          type="button"
          className="btn btn-primary"
          onClick={() => setActiveTab("new-analysis")}
        >
          Upload Report
        </button>
      </div>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      <div className="alert alert-warning" role="note">
        <ShieldAlert size={17} style={{ flexShrink: 0, marginTop: 1 }} />
        <div>
          <strong>Unverified Claims Only:</strong> Automated repository code
          verification has not been implemented yet. Claims listed below are
          extracted from the report text and are marked{" "}
          <strong>Pending Code Verification</strong>.
        </div>
      </div>

      <section className="card">
        <div className="card-header">
          <div>
            <h2 className="card-title">
              {claimsData.filename ?? "Uploaded Report"} — {claimsData.total_claims}{" "}
              Atomic Claim(s)
            </h2>
            <p className="card-description">
              Processed {claimsData.total_segments_processed} segment(s) using{" "}
              <span className="mono">
                {claimsData.provider}/{claimsData.model}
              </span>
              .
            </p>
          </div>
          {reportData && (
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => void retryClaimExtraction()}
            >
              <RefreshCw size={13} />
              Re-run Extraction
            </button>
          )}
        </div>

        <div
          style={{
            display: "flex",
            flexWrap: "wrap",
            gap: 12,
            alignItems: "center",
            justifyContent: "space-between",
            marginBottom: 14,
          }}
        >
          <div className="filter-bar" style={{ marginBottom: 0 }}>
            <button
              type="button"
              className={`filter-pill ${selectedCategory === "all" ? "active" : ""}`}
              onClick={() => setSelectedCategory("all")}
            >
              All ({claimsData.total_claims})
            </button>
            {Object.entries(categoryCounts).map(([cat, count]) => (
              <button
                key={cat}
                type="button"
                className={`filter-pill ${selectedCategory === cat ? "active" : ""}`}
                onClick={() => setSelectedCategory(cat)}
              >
                {CATEGORY_LABELS[cat as ClaimCategory] ?? cat} ({count})
              </button>
            ))}
          </div>

          <input
            type="search"
            className="text-input"
            style={{ maxWidth: 260 }}
            placeholder="Filter claims or technologies..."
            aria-label="Filter claims"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
          />
        </div>

        {filteredClaims.length === 0 ? (
          <div className="empty-state" style={{ padding: "28px 16px" }}>
            No claims match the current filter.
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            {filteredClaims.map((claim) => (
              <article key={claim.claim_index} className="claim-card">
                <div
                  style={{
                    display: "flex",
                    flexWrap: "wrap",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: 8,
                  }}
                >
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                    <span className="badge badge-accent">
                      {CATEGORY_LABELS[claim.category] ?? claim.category}
                    </span>
                    <span className="badge">
                      <BookOpen size={11} />
                      {claim.source.location_label}
                    </span>
                    <span className="badge mono" style={{ fontSize: 11 }}>
                      segment #{claim.source.segment_index}
                    </span>
                  </div>
                  <span className="badge badge-warning">
                    Unverified · Pending Code Verification
                  </span>
                </div>

                <div style={{ fontSize: 14.5, fontWeight: 600, color: "var(--text-primary)" }}>
                  {claim.claim_text}
                </div>

                {claim.technologies.length > 0 && (
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                    {claim.technologies.map((tech) => (
                      <span key={tech} className="badge mono">
                        {tech}
                      </span>
                    ))}
                  </div>
                )}

                <div className="claim-source-box">
                  <div
                    style={{
                      fontSize: 11,
                      fontWeight: 600,
                      textTransform: "uppercase",
                      letterSpacing: "0.04em",
                      color: "var(--text-muted)",
                      marginBottom: 4,
                    }}
                  >
                    Supporting Report Excerpt ({claim.source.source_type})
                  </div>
                  “{claim.source.source_text}”
                </div>
              </article>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
