import { describe, expect, it } from "vitest";

import {
  MAX_REPORT_SIZE_BYTES,
  formatBytes,
  validateBranchInput,
  validateGitHubUrl,
  validateReportFile,
} from "./validation";

describe("validation helpers", () => {
  it("validates PDF and DOCX files and rejects invalid files", () => {
    const validPdf = new File(["%PDF-1.4 content"], "report.pdf", {
      type: "application/pdf",
    });
    const validDocx = new File(["PK\x03\x04content"], "report.docx", {
      type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    });
    const badExt = new File(["hello"], "notes.txt", { type: "text/plain" });
    const emptyFile = new File([], "empty.pdf", { type: "application/pdf" });
    const oversizedFile = new File(["x"], "huge.pdf", { type: "application/pdf" });
    Object.defineProperty(oversizedFile, "size", {
      value: MAX_REPORT_SIZE_BYTES + 1,
    });

    expect(validateReportFile(validPdf)).toBeNull();
    expect(validateReportFile(validDocx)).toBeNull();
    expect(validateReportFile(null)).toMatch(/select a PDF or DOCX/i);
    expect(validateReportFile(badExt)).toMatch(/Only \.pdf and \.docx/i);
    expect(validateReportFile(emptyFile)).toMatch(/empty/i);
    expect(validateReportFile(oversizedFile)).toMatch(/10 MB/i);
  });

  it("validates public GitHub HTTPS URLs", () => {
    expect(validateGitHubUrl("https://github.com/octocat/Hello-World")).toBeNull();
    expect(validateGitHubUrl("https://github.com/octocat/Hello-World.git")).toBeNull();
    expect(validateGitHubUrl("https://www.github.com/fastapi/fastapi/")).toBeNull();

    expect(validateGitHubUrl("")).toMatch(/enter a public GitHub/i);
    expect(validateGitHubUrl("http://github.com/a/b")).toMatch(/HTTPS/i);
    expect(validateGitHubUrl("https://gitlab.com/a/b")).toMatch(/github\.com/i);
    expect(validateGitHubUrl("https://github.com/a/b/tree/main")).toMatch(/owner.*repo/i);
    expect(validateGitHubUrl("https://user:pass@github.com/a/b")).toMatch(/clean/i);
  });

  it("validates optional branch input and formats bytes", () => {
    expect(validateBranchInput("")).toBeNull();
    expect(validateBranchInput("feature/jwt-auth")).toBeNull();
    expect(validateBranchInput("main..dev")).toMatch(/Invalid Git branch/i);
    expect(validateBranchInput("release.lock")).toMatch(/Invalid Git branch/i);

    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(2048)).toBe("2.0 KB");
  });
});
