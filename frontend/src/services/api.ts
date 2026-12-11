import type {
  ClaimExtractionRequest,
  ClaimExtractionResponse,
  HealthResponse,
  ReportIngestionResponse,
  RepositorySnapshotRequest,
  RepositorySnapshotResponse,
} from "../types/api";

export const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/+$/, "");

export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

function buildUrl(path: string): string {
  return `${API_BASE_URL}${path}`;
}

async function parseErrorDetail(response: Response): Promise<string> {
  try {
    const data = (await response.json()) as { detail?: unknown; message?: unknown };
    if (typeof data.detail === "string" && data.detail.trim()) {
      return data.detail;
    }
    if (Array.isArray(data.detail) && data.detail.length > 0) {
      const first = data.detail[0] as { msg?: unknown };
      if (typeof first?.msg === "string") {
        return first.msg;
      }
    }
    if (typeof data.message === "string" && data.message.trim()) {
      return data.message;
    }
  } catch {
    // Non-JSON error body; fall back to HTTP status text below.
  }
  return response.statusText || `Request failed with status ${response.status}`;
}

async function requestJson<T>(path: string, init: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(buildUrl(path), init);
  } catch (err) {
    const msg = err instanceof Error ? err.message : "Network error";
    throw new ApiError(0, `Unable to reach ProjectPulse backend: ${msg}`);
  }

  if (!response.ok) {
    const detail = await parseErrorDetail(response);
    throw new ApiError(response.status, detail);
  }

  return (await response.json()) as T;
}

export const projectPulseApi = {
  checkHealth(): Promise<HealthResponse> {
    return requestJson<HealthResponse>("/health", { method: "GET" });
  },

  uploadReport(file: File): Promise<ReportIngestionResponse> {
    const formData = new FormData();
    formData.append("file", file);
    return requestJson<ReportIngestionResponse>("/api/v1/reports/upload", {
      method: "POST",
      body: formData,
    });
  },

  extractClaims(payload: ClaimExtractionRequest): Promise<ClaimExtractionResponse> {
    return requestJson<ClaimExtractionResponse>("/api/v1/claims/extract", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
  },

  extractClaimsFromReport(file: File): Promise<ClaimExtractionResponse> {
    const formData = new FormData();
    formData.append("file", file);
    return requestJson<ClaimExtractionResponse>("/api/v1/claims/extract-from-report", {
      method: "POST",
      body: formData,
    });
  },

  createRepositorySnapshot(
    payload: RepositorySnapshotRequest
  ): Promise<RepositorySnapshotResponse> {
    return requestJson<RepositorySnapshotResponse>("/api/v1/repositories/snapshot", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        repository_url: payload.repository_url.trim(),
        branch: payload.branch?.trim() ? payload.branch.trim() : null,
      }),
    });
  },
};
