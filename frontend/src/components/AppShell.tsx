import {
  Activity,
  FileSearch,
  FolderGit2,
  LayoutDashboard,
  PlusCircle,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";
import type { ReactNode } from "react";

import { useAnalysis } from "../context/AnalysisContext";
import type { NavTabId } from "../types/workspace";

const NAV_ITEMS: {
  id: NavTabId;
  label: string;
  title: string;
  subtitle: string;
  icon: typeof LayoutDashboard;
}[] = [
  {
    id: "dashboard",
    label: "Dashboard",
    title: "Dashboard",
    subtitle: "Workspace overview, session activity, and pipeline readiness.",
    icon: LayoutDashboard,
  },
  {
    id: "new-analysis",
    label: "New Analysis",
    title: "New Analysis",
    subtitle: "Upload a PDF/DOCX report and connect a public GitHub repository.",
    icon: PlusCircle,
  },
  {
    id: "claims",
    label: "Claim Extraction",
    title: "Extracted Technical Claims",
    subtitle: "Atomic implementation claims traced to original report locations.",
    icon: FileSearch,
  },
  {
    id: "repository",
    label: "Repository Snapshot",
    title: "GitHub Repository Snapshot",
    subtitle: "Immutable commit metadata and extracted repository statistics.",
    icon: FolderGit2,
  },
  {
    id: "overview",
    label: "Analysis Overview",
    title: "Analysis Overview",
    subtitle: "End-to-end report ingestion and repository processing status.",
    icon: Activity,
  },
];

export function AppShell({ children }: { children: ReactNode }) {
  const {
    activeTab,
    setActiveTab,
    backendHealth,
    refreshBackendHealth,
    claimsData,
    repositoryData,
    resetAnalysis,
  } = useAnalysis();

  const currentMeta =
    NAV_ITEMS.find((item) => item.id === activeTab) ?? NAV_ITEMS[0];

  return (
    <div className="app-shell">
      <aside className="sidebar" aria-label="Primary navigation">
        <div className="brand">
          <div className="brand-mark" aria-hidden="true">
            <ShieldCheck size={18} />
          </div>
          <div>
            <div className="brand-title">ProjectPulse</div>
            <div className="brand-subtitle">Academic Claim Audit</div>
          </div>
        </div>

        <nav className="nav-list">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const isActive = item.id === activeTab;
            let countLabel: string | null = null;
            if (item.id === "claims" && claimsData) {
              countLabel = String(claimsData.total_claims);
            } else if (item.id === "repository" && repositoryData) {
              countLabel = String(repositoryData.file_count);
            }

            return (
              <button
                key={item.id}
                type="button"
                className={`nav-item ${isActive ? "active" : ""}`}
                onClick={() => setActiveTab(item.id)}
                aria-current={isActive ? "page" : undefined}
              >
                <span className="nav-item-left">
                  <Icon size={16} />
                  <span>{item.label}</span>
                </span>
                {countLabel !== null && (
                  <span className="nav-count">{countLabel}</span>
                )}
              </button>
            );
          })}
        </nav>

        <div className="sidebar-footer">
          <div className="health-pill" role="status" aria-label="Backend status">
            <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
              <span className={`health-dot ${backendHealth}`} />
              <span>
                API:{" "}
                {backendHealth === "healthy"
                  ? "Connected"
                  : backendHealth === "checking"
                    ? "Checking..."
                    : "Offline"}
              </span>
            </span>
            <button
              type="button"
              className="btn btn-sm"
              style={{ padding: "2px 6px" }}
              onClick={() => void refreshBackendHealth()}
              aria-label="Refresh backend status"
              title="Refresh backend health"
            >
              <RefreshCw size={12} />
            </button>
          </div>
        </div>
      </aside>

      <div className="main-area">
        <header className="topbar">
          <div>
            <h1 className="topbar-title">{currentMeta.title}</h1>
            <p className="topbar-subtitle">{currentMeta.subtitle}</p>
          </div>
          <div className="topbar-actions">
            <button type="button" className="btn" onClick={resetAnalysis}>
              Reset Session
            </button>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => setActiveTab("new-analysis")}
            >
              <PlusCircle size={15} />
              New Analysis
            </button>
          </div>
        </header>

        <main className="page-content">{children}</main>
      </div>
    </div>
  );
}
