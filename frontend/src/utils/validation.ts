export const MAX_REPORT_SIZE_BYTES = 10 * 1024 * 1024;

const ALLOWED_EXTENSIONS = [".pdf", ".docx"];
const GITHUB_OWNER_RE = /^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$/;
const GITHUB_REPO_RE = /^[A-Za-z0-9._-]{1,100}$/;
const INVALID_BRANCH_RE = /[\x00-\x1f\x7f\s\\~^:?*[]/;

export function validateReportFile(file: File | null): string | null {
  if (!file) {
    return "Please select a PDF or DOCX project report.";
  }

  const lowerName = file.name.toLowerCase();
  const hasAllowedExtension = ALLOWED_EXTENSIONS.some((ext) => lowerName.endsWith(ext));
  if (!hasAllowedExtension) {
    return "Unsupported file type. Only .pdf and .docx reports are accepted.";
  }

  if (file.size === 0) {
    return "The selected file is empty (0 bytes).";
  }

  if (file.size > MAX_REPORT_SIZE_BYTES) {
    return "File exceeds the 10 MB maximum upload limit.";
  }

  return null;
}

export function validateGitHubUrl(rawUrl: string): string | null {
  const trimmed = rawUrl.trim();
  if (!trimmed) {
    return "Please enter a public GitHub repository URL.";
  }

  let parsed: URL;
  try {
    parsed = new URL(trimmed);
  } catch {
    return "Enter a valid URL (for example, https://github.com/owner/repository).";
  }

  if (parsed.protocol !== "https:") {
    return "Only HTTPS GitHub URLs are supported.";
  }

  if (parsed.username || parsed.password || parsed.port || parsed.search || parsed.hash) {
    return "Repository URL must be a clean https://github.com/<owner>/<repo> URL.";
  }

  const host = parsed.hostname.toLowerCase();
  if (host !== "github.com" && host !== "www.github.com") {
    return "Only github.com repository URLs are permitted.";
  }

  const segments = parsed.pathname.split("/").filter(Boolean);
  if (segments.length !== 2) {
    return "URL must follow https://github.com/<owner>/<repo>.";
  }

  const [owner, rawRepo] = segments;
  const repoName = rawRepo.endsWith(".git") ? rawRepo.slice(0, -4) : rawRepo;

  if (!GITHUB_OWNER_RE.test(owner) || !repoName || repoName === "." || repoName === ".." || !GITHUB_REPO_RE.test(repoName)) {
    return "Invalid GitHub owner or repository name.";
  }

  return null;
}

export function validateBranchInput(branch: string): string | null {
  const trimmed = branch.trim();
  if (!trimmed) {
    return null;
  }

  if (
    INVALID_BRANCH_RE.test(trimmed) ||
    trimmed.includes("..") ||
    trimmed.includes("@{") ||
    trimmed.includes("//") ||
    trimmed.startsWith("/") ||
    trimmed.endsWith("/") ||
    trimmed.startsWith(".") ||
    trimmed.endsWith(".") ||
    trimmed.endsWith(".lock")
  ) {
    return "Invalid Git branch name.";
  }

  return null;
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) {
    return `${bytes} B`;
  }
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(1)} KB`;
  }
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}
