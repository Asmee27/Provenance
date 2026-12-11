import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import App from "./App";

const SAMPLE_SHA = "1234567890abcdef1234567890abcdef12345678";

function mockBackendFetch(options?: { failClaims?: boolean }) {
  return vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url === "/health") {
      return new Response(
        JSON.stringify({ status: "healthy", application: "ProjectPulse" }),
        { status: 200 }
      );
    }
    if (url === "/api/v1/reports/upload") {
      return new Response(
        JSON.stringify({
          filename: "project_report.pdf",
          file_type: "pdf",
          size_bytes: 2048,
          sha256: "b".repeat(64),
          total_segments: 1,
          total_characters: 64,
          source_metadata: {
            page_count: 2,
            paragraph_count: null,
            non_empty_segments: 1,
          },
          normalized_text: "Implements JWT authentication and uses FastAPI.",
          segments: [
            {
              segment_index: 0,
              source_type: "pdf_page",
              page_number: 2,
              paragraph_index: null,
              location_label: "page 2",
              text: "Implements JWT authentication and uses FastAPI.",
              char_count: 47,
            },
          ],
        }),
        { status: 200 }
      );
    }
    if (url === "/api/v1/claims/extract") {
      if (options?.failClaims) {
        return new Response(
          JSON.stringify({ detail: "LLM_API_KEY must be configured." }),
          { status: 503 }
        );
      }
      return new Response(
        JSON.stringify({
          filename: "project_report.pdf",
          file_type: "pdf",
          total_segments_processed: 1,
          total_claims: 2,
          provider: "openai",
          model: "gpt-4o-mini",
          claims: [
            {
              claim_index: 0,
              claim_text: "The backend implements JWT authentication.",
              category: "authentication",
              technologies: ["JWT"],
              is_atomic: true,
              source: {
                source_type: "pdf_page",
                segment_index: 0,
                page_number: 2,
                paragraph_index: null,
                location_label: "page 2",
                source_text: "Implements JWT authentication",
              },
            },
            {
              claim_index: 1,
              claim_text: "The backend uses FastAPI.",
              category: "framework",
              technologies: ["FastAPI"],
              is_atomic: true,
              source: {
                source_type: "pdf_page",
                segment_index: 0,
                page_number: 2,
                paragraph_index: null,
                location_label: "page 2",
                source_text: "uses FastAPI.",
              },
            },
          ],
        }),
        { status: 200 }
      );
    }
    if (url === "/api/v1/repositories/snapshot") {
      return new Response(
        JSON.stringify({
          repository_url: "https://github.com/student/projectpulse-demo",
          owner: "student",
          name: "projectpulse-demo",
          full_name: "student/projectpulse-demo",
          branch: "develop",
          default_branch: "main",
          commit_sha: SAMPLE_SHA,
          immutable_ref: `student/projectpulse-demo@${SAMPLE_SHA}`,
          description: "Student FastAPI project",
          primary_language: "Python",
          reported_size_kb: 24,
          archive_size_bytes: 4096,
          extracted_size_bytes: 8192,
          file_count: 2,
          python_file_count: 1,
          sample_files: ["README.md", "app/main.py"],
          workspace_cleaned_up: true,
        }),
        { status: 200 }
      );
    }
    return new Response("Not Found", { status: 404 });
  });
}

describe("ProjectPulse frontend workflows", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("shows honest empty dashboard state without fabricated stats", async () => {
    vi.stubGlobal("fetch", mockBackendFetch());
    render(<App />);

    expect(screen.getByText(/No activity recorded yet/i)).toBeInTheDocument();
    expect(screen.getByText(/Pending Phase 4/i)).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByText(/API: Connected/i)).toBeInTheDocument();
    });
  });

  it("validates inputs and completes full report, claim extraction, and repo snapshot workflow", async () => {
    const user = userEvent.setup();
    vi.stubGlobal("fetch", mockBackendFetch());
    render(<App />);

    await user.click(screen.getByRole("button", { name: /Start New Analysis/i }));

    // Empty submit shows validation message
    await user.click(screen.getByRole("button", { name: /Run Analysis/i }));
    expect(
      screen.getByText(/Upload a PDF\/DOCX report, enter a GitHub repository URL/i)
    ).toBeInTheDocument();

    // Invalid GitHub URL rejected before network request
    const urlInput = screen.getByLabelText(/Public Repository URL/i);
    await user.type(urlInput, "https://gitlab.com/student/bad");
    await user.click(screen.getByRole("button", { name: /Run Analysis/i }));
    expect(
      screen.getByText(/Only github\.com repository URLs are permitted/i)
    ).toBeInTheDocument();

    // Provide valid inputs
    await user.clear(urlInput);
    await user.type(urlInput, "https://github.com/student/projectpulse-demo");
    await user.type(screen.getByLabelText(/Branch \(optional\)/i), "develop");

    const fileInput = document.getElementById("report-file-input") as HTMLInputElement;
    const pdfFile = new File(["%PDF-1.4\ncontent"], "project_report.pdf", {
      type: "application/pdf",
    });
    await user.upload(fileInput, pdfFile);

    await user.click(screen.getByRole("button", { name: /Run Analysis/i }));

    // Lands on Analysis Overview with completed status
    await waitFor(() => {
      expect(
        screen.getByRole("heading", { name: /Analysis Overview/i })
      ).toBeInTheDocument();
    });
    expect(screen.getByText("project_report.pdf")).toBeInTheDocument();
    expect(screen.getByText("student/projectpulse-demo")).toBeInTheDocument();
    expect(screen.getByText(SAMPLE_SHA)).toBeInTheDocument();

    // Inspect Claim Extraction screen: claims must never be marked verified
    await user.click(screen.getByRole("button", { name: /Inspect Claims/i }));
    expect(
      screen.getByText("The backend implements JWT authentication.")
    ).toBeInTheDocument();
    expect(screen.getByText("The backend uses FastAPI.")).toBeInTheDocument();
    expect(
      screen.getAllByText(/Unverified · Pending Code Verification/i)
    ).toHaveLength(2);
    expect(screen.getAllByText("page 2")).toHaveLength(2);

    // Filter by category
    await user.click(screen.getByRole("button", { name: /Authentication \(1\)/i }));
    expect(
      screen.getByText("The backend implements JWT authentication.")
    ).toBeInTheDocument();
    expect(screen.queryByText("The backend uses FastAPI.")).not.toBeInTheDocument();

    // Inspect Repository Snapshot screen
    await user.click(screen.getByRole("button", { name: /Repository Snapshot/i }));
    expect(screen.getByText("Workspace Cleaned Up")).toBeInTheDocument();
    expect(screen.getByText("app/main.py")).toBeInTheDocument();
    expect(screen.getByText(SAMPLE_SHA)).toBeInTheDocument();
  });

  it("preserves repository snapshot when claim extraction fails with 503", async () => {
    const user = userEvent.setup();
    vi.stubGlobal("fetch", mockBackendFetch({ failClaims: true }));
    render(<App />);

    await user.click(screen.getByRole("button", { name: /Start New Analysis/i }));
    const urlInput = screen.getByLabelText(/Public Repository URL/i);
    await user.type(urlInput, "https://github.com/student/projectpulse-demo");

    const fileInput = document.getElementById("report-file-input") as HTMLInputElement;
    await user.upload(
      fileInput,
      new File(["%PDF-1.4\ncontent"], "project_report.pdf", {
        type: "application/pdf",
      })
    );

    await user.click(screen.getByRole("button", { name: /Run Analysis/i }));

    await waitFor(() => {
      expect(
        screen.getByText(/LLM_API_KEY must be configured/i)
      ).toBeInTheDocument();
    });
    expect(screen.getByText("student/projectpulse-demo")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /Retry Claim Extraction/i })
    ).toBeInTheDocument();
  });
});
