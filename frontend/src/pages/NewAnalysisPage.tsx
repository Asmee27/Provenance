import {
  FileText,
  FolderGit2,
  Loader2,
  Play,
  Sparkles,
  Upload,
  X,
} from "lucide-react";
import { useRef, useState, type DragEvent, type FormEvent } from "react";

import { useAnalysis } from "../context/AnalysisContext";
import {
  formatBytes,
  validateBranchInput,
  validateGitHubUrl,
  validateReportFile,
} from "../utils/validation";

export function NewAnalysisPage() {
  const {
    isRunning,
    runFullAnalysis,
    runSingleStepReportClaims,
    lastRepoInput,
  } = useAnalysis();

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [repositoryUrl, setRepositoryUrl] = useState(
    lastRepoInput.repositoryUrl
  );
  const [branch, setBranch] = useState(lastRepoInput.branch);
  const [isDragging, setIsDragging] = useState(false);

  const [fileError, setFileError] = useState<string | null>(null);
  const [urlError, setUrlError] = useState<string | null>(null);
  const [branchError, setBranchError] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);

  const handleFileSelected = (file: File | null) => {
    setFormError(null);
    if (!file) {
      setSelectedFile(null);
      setFileError(null);
      return;
    }
    const error = validateReportFile(file);
    if (error) {
      setSelectedFile(null);
      setFileError(error);
      return;
    }
    setSelectedFile(file);
    setFileError(null);
  };

  const handleDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setIsDragging(false);
    const file = event.dataTransfer.files?.[0] ?? null;
    handleFileSelected(file);
  };

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setFormError(null);

    const hasFile = selectedFile !== null;
    const hasRepo = repositoryUrl.trim().length > 0;

    if (!hasFile && !hasRepo) {
      setFormError(
        "Upload a PDF/DOCX report, enter a GitHub repository URL, or provide both."
      );
      return;
    }

    const nextFileError = hasFile ? validateReportFile(selectedFile) : null;
    const nextUrlError = hasRepo ? validateGitHubUrl(repositoryUrl) : null;
    const nextBranchError = hasRepo ? validateBranchInput(branch) : null;

    setFileError(nextFileError);
    setUrlError(nextUrlError);
    setBranchError(nextBranchError);

    if (nextFileError || nextUrlError || nextBranchError) {
      return;
    }

    await runFullAnalysis({
      file: selectedFile,
      repositoryUrl,
      branch,
    });
  };

  const handleSingleStepExtraction = async () => {
    setFormError(null);
    const err = validateReportFile(selectedFile);
    setFileError(err);
    if (err || !selectedFile) {
      return;
    }
    await runSingleStepReportClaims(selectedFile);
  };

  return (
    <form className="form-stack" onSubmit={(e) => void handleSubmit(e)} noValidate>
      {formError && (
        <div className="alert alert-danger" role="alert">
          {formError}
        </div>
      )}

      <div className="two-col-grid">
        <section className="card">
          <div className="card-header">
            <div>
              <h2 className="card-title">1. Student Project Report</h2>
              <p className="card-description">
                Upload a PDF or DOCX report (up to 10 MB) for text extraction.
              </p>
            </div>
            <FileText size={18} style={{ color: "var(--accent-primary)" }} />
          </div>

          <div
            className={`dropzone ${isDragging ? "dragging" : ""}`}
            role="button"
            tabIndex={0}
            aria-label="Upload project report"
            onClick={() => fileInputRef.current?.click()}
            onKeyDown={(e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                fileInputRef.current?.click();
              }
            }}
            onDragOver={(e) => {
              e.preventDefault();
              setIsDragging(true);
            }}
            onDragLeave={() => setIsDragging(false)}
            onDrop={handleDrop}
          >
            <input
              ref={fileInputRef}
              id="report-file-input"
              type="file"
              accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
              className="dropzone-input"
              onChange={(e) => handleFileSelected(e.target.files?.[0] ?? null)}
            />
            <Upload
              size={24}
              style={{ color: "var(--accent-primary)", marginBottom: 8 }}
            />
            <div style={{ fontWeight: 600, fontSize: 13.5 }}>
              Click to choose a file or drag and drop
            </div>
            <div className="field-hint">
              Supported formats: .pdf, .docx (max 10 MB)
            </div>
          </div>

          {selectedFile && (
            <div
              style={{
                marginTop: 12,
                padding: "10px 12px",
                borderRadius: "var(--radius-sm)",
                border: "1px solid var(--border-subtle)",
                background: "var(--bg-canvas)",
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                gap: 10,
              }}
            >
              <div>
                <div style={{ fontWeight: 600, fontSize: 13 }}>
                  {selectedFile.name}
                </div>
                <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
                  {formatBytes(selectedFile.size)}
                </div>
              </div>
              <button
                type="button"
                className="btn btn-sm"
                aria-label="Remove selected file"
                onClick={() => {
                  handleFileSelected(null);
                  if (fileInputRef.current) {
                    fileInputRef.current.value = "";
                  }
                }}
              >
                <X size={13} />
              </button>
            </div>
          )}

          {fileError && (
            <p className="field-error" role="alert">
              {fileError}
            </p>
          )}
        </section>

        <section className="card">
          <div className="card-header">
            <div>
              <h2 className="card-title">2. GitHub Repository</h2>
              <p className="card-description">
                Provide a public GitHub URL to resolve an immutable commit snapshot.
              </p>
            </div>
            <FolderGit2 size={18} style={{ color: "var(--accent-primary)" }} />
          </div>

          <div className="form-stack">
            <div>
              <label htmlFor="github-url-input" className="field-label">
                Public Repository URL
              </label>
              <input
                id="github-url-input"
                type="url"
                className="text-input"
                placeholder="https://github.com/owner/repository"
                value={repositoryUrl}
                onChange={(e) => {
                  setRepositoryUrl(e.target.value);
                  if (urlError) {
                    setUrlError(null);
                  }
                }}
              />
              <p className="field-hint">
                Only public HTTPS github.com repositories are supported.
              </p>
              {urlError && (
                <p className="field-error" role="alert">
                  {urlError}
                </p>
              )}
            </div>

            <div>
              <label htmlFor="github-branch-input" className="field-label">
                Branch (optional)
              </label>
              <input
                id="github-branch-input"
                type="text"
                className="text-input"
                placeholder="main"
                value={branch}
                onChange={(e) => {
                  setBranch(e.target.value);
                  if (branchError) {
                    setBranchError(null);
                  }
                }}
              />
              <p className="field-hint">
                Defaults to <code>main</code> when left blank.
              </p>
              {branchError && (
                <p className="field-error" role="alert">
                  {branchError}
                </p>
              )}
            </div>
          </div>
        </section>
      </div>

      <section
        className="card"
        style={{
          display: "flex",
          flexWrap: "wrap",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 12,
        }}
      >
        <div style={{ fontSize: 13, color: "var(--text-secondary)" }}>
          Runs report parsing, atomic claim extraction, and commit-pinned GitHub
          snapshot inspection.
        </div>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 10 }}>
          {selectedFile && !repositoryUrl.trim() && (
            <button
              type="button"
              className="btn"
              disabled={isRunning}
              onClick={() => void handleSingleStepExtraction()}
            >
              <Sparkles size={15} />
              Single-Step Extract Claims
            </button>
          )}
          <button
            type="submit"
            className="btn btn-primary"
            disabled={isRunning}
          >
            {isRunning ? (
              <>
                <Loader2 size={15} className="spin" />
                Running Analysis...
              </>
            ) : (
              <>
                <Play size={15} />
                Run Analysis
              </>
            )}
          </button>
        </div>
      </section>
    </form>
  );
}
