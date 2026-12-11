import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, projectPulseApi } from "./api";

describe("projectPulseApi", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("uploads report via multipart FormData", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          filename: "report.pdf",
          file_type: "pdf",
          size_bytes: 120,
          sha256: "a".repeat(64),
          total_segments: 1,
          total_characters: 20,
          source_metadata: {
            page_count: 1,
            paragraph_count: null,
            non_empty_segments: 1,
          },
          normalized_text: "Uses FastAPI backend",
          segments: [],
        }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      )
    );
    vi.stubGlobal("fetch", fetchMock);

    const file = new File(["%PDF-1.4"], "report.pdf", { type: "application/pdf" });
    const res = await projectPulseApi.uploadReport(file);

    expect(res.filename).toBe("report.pdf");
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/api/v1/reports/upload");
    expect(init.method).toBe("POST");
    expect(init.body).toBeInstanceOf(FormData);
  });

  it("calls claim extraction, single-step report claims, and repository snapshot endpoints", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            filename: "report.pdf",
            file_type: "pdf",
            total_segments_processed: 1,
            total_claims: 0,
            provider: "openai",
            model: "gpt-4o-mini",
            claims: [],
          }),
          { status: 200 }
        )
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            filename: "report.pdf",
            file_type: "pdf",
            total_segments_processed: 1,
            total_claims: 0,
            provider: "openai",
            model: "gpt-4o-mini",
            claims: [],
          }),
          { status: 200 }
        )
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            repository_url: "https://github.com/octocat/demo",
            owner: "octocat",
            name: "demo",
            full_name: "octocat/demo",
            branch: "main",
            default_branch: "main",
            commit_sha: "a".repeat(40),
            immutable_ref: `octocat/demo@${"a".repeat(40)}`,
            description: null,
            primary_language: "Python",
            reported_size_kb: 10,
            archive_size_bytes: 1024,
            extracted_size_bytes: 2048,
            file_count: 3,
            python_file_count: 2,
            sample_files: ["app/main.py"],
            workspace_cleaned_up: true,
          }),
          { status: 200 }
        )
      );
    vi.stubGlobal("fetch", fetchMock);

    await projectPulseApi.extractClaims({
      filename: "report.pdf",
      file_type: "pdf",
      segments: [
        {
          segment_index: 0,
          source_type: "pdf_page",
          page_number: 1,
          paragraph_index: null,
          location_label: "page 1",
          text: "Uses FastAPI.",
          char_count: 13,
        },
      ],
    });
    const file = new File(["%PDF-1.4"], "report.pdf", { type: "application/pdf" });
    await projectPulseApi.extractClaimsFromReport(file);
    const snap = await projectPulseApi.createRepositorySnapshot({
      repository_url: " https://github.com/octocat/demo ",
      branch: "",
    });

    expect(fetchMock.mock.calls[0]?.[0]).toBe("/api/v1/claims/extract");
    expect(fetchMock.mock.calls[1]?.[0]).toBe("/api/v1/claims/extract-from-report");
    expect(fetchMock.mock.calls[2]?.[0]).toBe("/api/v1/repositories/snapshot");
    expect(
      JSON.parse(String((fetchMock.mock.calls[2]?.[1] as RequestInit).body))
    ).toEqual({
      repository_url: "https://github.com/octocat/demo",
      branch: null,
    });
    expect(snap.workspace_cleaned_up).toBe(true);
  });

  it("throws ApiError with backend detail message on HTTP failures", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ detail: "LLM_API_KEY must be configured." }), {
          status: 503,
        })
      )
    );

    await expect(
      projectPulseApi.extractClaims({ segments: [] })
    ).rejects.toEqual(new ApiError(503, "LLM_API_KEY must be configured."));
  });
});
