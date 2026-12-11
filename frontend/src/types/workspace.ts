import type {
  ClaimExtractionResponse,
  ReportIngestionResponse,
  RepositorySnapshotResponse,
} from "./api";

export type NavTabId =
  | "dashboard"
  | "new-analysis"
  | "claims"
  | "repository"
  | "overview";

export type StageStatus = "idle" | "running" | "completed" | "error";

export type BackendHealthStatus = "checking" | "healthy" | "unreachable";

export interface ActivityEntry {
  id: string;
  timestamp: string;
  stage: "report" | "claims" | "repository";
  status: "completed" | "error";
  title: string;
  detail: string;
}

export interface AnalysisState {
  reportStatus: StageStatus;
  reportError: string | null;
  reportData: ReportIngestionResponse | null;

  claimsStatus: StageStatus;
  claimsError: string | null;
  claimsData: ClaimExtractionResponse | null;

  repositoryStatus: StageStatus;
  repositoryError: string | null;
  repositoryData: RepositorySnapshotResponse | null;

  lastRepoInput: {
    repositoryUrl: string;
    branch: string;
  };
  activities: ActivityEntry[];
}
