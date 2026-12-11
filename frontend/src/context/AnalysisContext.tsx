import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import { ApiError, projectPulseApi } from "../services/api";
import type {
  ActivityEntry,
  AnalysisState,
  BackendHealthStatus,
  NavTabId,
} from "../types/workspace";

interface RunFullAnalysisInput {
  file: File | null;
  repositoryUrl: string;
  branch: string;
}

interface AnalysisContextValue extends AnalysisState {
  activeTab: NavTabId;
  setActiveTab: (tab: NavTabId) => void;
  backendHealth: BackendHealthStatus;
  refreshBackendHealth: () => Promise<void>;
  isRunning: boolean;
  runFullAnalysis: (input: RunFullAnalysisInput) => Promise<void>;
  runSingleStepReportClaims: (file: File) => Promise<void>;
  retryClaimExtraction: () => Promise<void>;
  retryRepositorySnapshot: (repositoryUrl?: string, branch?: string) => Promise<void>;
  resetAnalysis: () => void;
}

const INITIAL_STATE: AnalysisState = {
  reportStatus: "idle",
  reportError: null,
  reportData: null,
  claimsStatus: "idle",
  claimsError: null,
  claimsData: null,
  repositoryStatus: "idle",
  repositoryError: null,
  repositoryData: null,
  lastRepoInput: {
    repositoryUrl: "",
    branch: "",
  },
  activities: [],
};

const AnalysisContext = createContext<AnalysisContextValue | null>(null);

function formatErrorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    return err.status > 0 ? `${err.detail} (HTTP ${err.status})` : err.detail;
  }
  if (err instanceof Error) {
    return err.message;
  }
  return "An unexpected error occurred.";
}

function createActivity(
  stage: ActivityEntry["stage"],
  status: ActivityEntry["status"],
  title: string,
  detail: string
): ActivityEntry {
  return {
    id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
    timestamp: new Date().toLocaleTimeString([], {
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    }),
    stage,
    status,
    title,
    detail,
  };
}

export function AnalysisProvider({ children }: { children: ReactNode }) {
  const [activeTab, setActiveTab] = useState<NavTabId>("dashboard");
  const [backendHealth, setBackendHealth] =
    useState<BackendHealthStatus>("checking");
  const [state, setState] = useState<AnalysisState>(INITIAL_STATE);

  const appendActivity = useCallback((entry: ActivityEntry) => {
    setState((prev) => ({
      ...prev,
      activities: [entry, ...prev.activities].slice(0, 20),
    }));
  }, []);

  const refreshBackendHealth = useCallback(async () => {
    setBackendHealth("checking");
    try {
      const res = await projectPulseApi.checkHealth();
      setBackendHealth(res.status === "healthy" ? "healthy" : "unreachable");
    } catch {
      setBackendHealth("unreachable");
    }
  }, []);

  useEffect(() => {
    void refreshBackendHealth();
  }, [refreshBackendHealth]);

  const runReportAndClaimsPipeline = useCallback(
    async (file: File) => {
      setState((prev) => ({
        ...prev,
        reportStatus: "running",
        reportError: null,
        reportData: null,
        claimsStatus: "idle",
        claimsError: null,
        claimsData: null,
      }));

      try {
        const report = await projectPulseApi.uploadReport(file);
        setState((prev) => ({
          ...prev,
          reportStatus: "completed",
          reportData: report,
          claimsStatus: "running",
          claimsError: null,
        }));
        appendActivity(
          createActivity(
            "report",
            "completed",
            `Parsed ${report.filename}`,
            `${report.total_segments} ${report.file_type === "pdf" ? "page" : "paragraph"} segment(s) normalized`
          )
        );

        try {
          const claims = await projectPulseApi.extractClaims({
            filename: report.filename,
            file_type: report.file_type,
            segments: report.segments,
          });
          setState((prev) => ({
            ...prev,
            claimsStatus: "completed",
            claimsData: claims,
          }));
          appendActivity(
            createActivity(
              "claims",
              "completed",
              `Extracted ${claims.total_claims} atomic claim(s)`,
              `Model ${claims.provider}/${claims.model}`
            )
          );
        } catch (err) {
          const msg = formatErrorMessage(err);
          setState((prev) => ({
            ...prev,
            claimsStatus: "error",
            claimsError: msg,
          }));
          appendActivity(
            createActivity("claims", "error", "Claim extraction failed", msg)
          );
        }
      } catch (err) {
        const msg = formatErrorMessage(err);
        setState((prev) => ({
          ...prev,
          reportStatus: "error",
          reportError: msg,
          claimsStatus: "idle",
          claimsError: null,
        }));
        appendActivity(
          createActivity("report", "error", `Report upload failed (${file.name})`, msg)
        );
      }
    },
    [appendActivity]
  );

  const runRepositoryPipeline = useCallback(
    async (repositoryUrl: string, branch: string) => {
      const normalizedUrl = repositoryUrl.trim();
      const normalizedBranch = branch.trim();

      setState((prev) => ({
        ...prev,
        repositoryStatus: "running",
        repositoryError: null,
        repositoryData: null,
        lastRepoInput: {
          repositoryUrl: normalizedUrl,
          branch: normalizedBranch,
        },
      }));

      try {
        const snapshot = await projectPulseApi.createRepositorySnapshot({
          repository_url: normalizedUrl,
          branch: normalizedBranch || null,
        });
        setState((prev) => ({
          ...prev,
          repositoryStatus: "completed",
          repositoryData: snapshot,
        }));
        appendActivity(
          createActivity(
            "repository",
            "completed",
            `Snapshotted ${snapshot.full_name}`,
            `${snapshot.branch} @ ${snapshot.commit_sha.slice(0, 7)} (${snapshot.file_count} files)`
          )
        );
      } catch (err) {
        const msg = formatErrorMessage(err);
        setState((prev) => ({
          ...prev,
          repositoryStatus: "error",
          repositoryError: msg,
        }));
        appendActivity(
          createActivity("repository", "error", "Repository snapshot failed", msg)
        );
      }
    },
    [appendActivity]
  );

  const runFullAnalysis = useCallback(
    async ({ file, repositoryUrl, branch }: RunFullAnalysisInput) => {
      const tasks: Promise<void>[] = [];
      if (file) {
        tasks.push(runReportAndClaimsPipeline(file));
      }
      if (repositoryUrl.trim()) {
        tasks.push(runRepositoryPipeline(repositoryUrl, branch));
      }
      await Promise.allSettled(tasks);
      setActiveTab("overview");
    },
    [runReportAndClaimsPipeline, runRepositoryPipeline]
  );

  const runSingleStepReportClaims = useCallback(
    async (file: File) => {
      setState((prev) => ({
        ...prev,
        reportStatus: "running",
        reportError: null,
        reportData: null,
        claimsStatus: "running",
        claimsError: null,
        claimsData: null,
      }));

      try {
        const claims = await projectPulseApi.extractClaimsFromReport(file);
        setState((prev) => ({
          ...prev,
          reportStatus: "completed",
          claimsStatus: "completed",
          claimsData: claims,
        }));
        appendActivity(
          createActivity(
            "claims",
            "completed",
            `Extracted ${claims.total_claims} claim(s) from ${file.name}`,
            `${claims.total_segments_processed} segment(s) via ${claims.provider}/${claims.model}`
          )
        );
        setActiveTab("claims");
      } catch (err) {
        const msg = formatErrorMessage(err);
        setState((prev) => ({
          ...prev,
          reportStatus: "error",
          reportError: msg,
          claimsStatus: "error",
          claimsError: msg,
        }));
        appendActivity(
          createActivity("claims", "error", `Direct extraction failed (${file.name})`, msg)
        );
      }
    },
    [appendActivity]
  );

  const retryClaimExtraction = useCallback(async () => {
    const report = state.reportData;
    if (!report) {
      return;
    }

    setState((prev) => ({
      ...prev,
      claimsStatus: "running",
      claimsError: null,
    }));

    try {
      const claims = await projectPulseApi.extractClaims({
        filename: report.filename,
        file_type: report.file_type,
        segments: report.segments,
      });
      setState((prev) => ({
        ...prev,
        claimsStatus: "completed",
        claimsData: claims,
      }));
      appendActivity(
        createActivity(
          "claims",
          "completed",
          `Extracted ${claims.total_claims} atomic claim(s)`,
          `Model ${claims.provider}/${claims.model}`
        )
      );
    } catch (err) {
      const msg = formatErrorMessage(err);
      setState((prev) => ({
        ...prev,
        claimsStatus: "error",
        claimsError: msg,
      }));
      appendActivity(
        createActivity("claims", "error", "Claim extraction failed", msg)
      );
    }
  }, [appendActivity, state.reportData]);

  const retryRepositorySnapshot = useCallback(
    async (repositoryUrl?: string, branch?: string) => {
      const url = repositoryUrl ?? state.lastRepoInput.repositoryUrl;
      const br = branch ?? state.lastRepoInput.branch;
      if (!url) {
        return;
      }
      await runRepositoryPipeline(url, br);
    },
    [runRepositoryPipeline, state.lastRepoInput]
  );

  const resetAnalysis = useCallback(() => {
    setState(INITIAL_STATE);
    setActiveTab("new-analysis");
  }, []);

  const isRunning =
    state.reportStatus === "running" ||
    state.claimsStatus === "running" ||
    state.repositoryStatus === "running";

  const value = useMemo<AnalysisContextValue>(
    () => ({
      ...state,
      activeTab,
      setActiveTab,
      backendHealth,
      refreshBackendHealth,
      isRunning,
      runFullAnalysis,
      runSingleStepReportClaims,
      retryClaimExtraction,
      retryRepositorySnapshot,
      resetAnalysis,
    }),
    [
      state,
      activeTab,
      backendHealth,
      refreshBackendHealth,
      isRunning,
      runFullAnalysis,
      runSingleStepReportClaims,
      retryClaimExtraction,
      retryRepositorySnapshot,
      resetAnalysis,
    ]
  );

  return (
    <AnalysisContext.Provider value={value}>{children}</AnalysisContext.Provider>
  );
}

export function useAnalysis(): AnalysisContextValue {
  const ctx = useContext(AnalysisContext);
  if (!ctx) {
    throw new Error("useAnalysis must be used within an AnalysisProvider");
  }
  return ctx;
}
