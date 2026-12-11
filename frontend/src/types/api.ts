export type ReportFileType = "pdf" | "docx";
export type SegmentSourceType = "pdf_page" | "docx_paragraph";

export type ClaimCategory =
  | "technology"
  | "framework"
  | "api"
  | "database"
  | "authentication"
  | "algorithm"
  | "feature"
  | "testing";

export interface ReportSegment {
  segment_index: number;
  source_type: SegmentSourceType;
  page_number: number | null;
  paragraph_index: number | null;
  location_label: string;
  text: string;
  char_count: number;
}

export interface ReportSourceMetadata {
  page_count: number | null;
  paragraph_count: number | null;
  non_empty_segments: number;
}

export interface ReportIngestionResponse {
  filename: string;
  file_type: ReportFileType;
  size_bytes: number;
  sha256: string;
  total_segments: number;
  total_characters: number;
  source_metadata: ReportSourceMetadata;
  normalized_text: string;
  segments: ReportSegment[];
}

export interface ClaimSource {
  source_type: SegmentSourceType;
  segment_index: number;
  page_number: number | null;
  paragraph_index: number | null;
  location_label: string;
  source_text: string;
}

export interface ExtractedClaim {
  claim_index: number;
  claim_text: string;
  category: ClaimCategory;
  technologies: string[];
  is_atomic: boolean;
  source: ClaimSource;
}

export interface ClaimExtractionRequest {
  filename?: string | null;
  file_type?: ReportFileType | null;
  segments: ReportSegment[];
}

export interface ClaimExtractionResponse {
  filename: string | null;
  file_type: ReportFileType | null;
  total_segments_processed: number;
  total_claims: number;
  provider: string;
  model: string;
  claims: ExtractedClaim[];
}

export interface RepositorySnapshotRequest {
  repository_url: string;
  branch?: string | null;
}

export interface RepositorySnapshotResponse {
  repository_url: string;
  owner: string;
  name: string;
  full_name: string;
  branch: string;
  default_branch: string;
  commit_sha: string;
  immutable_ref: string;
  description: string | null;
  primary_language: string | null;
  reported_size_kb: number;
  archive_size_bytes: number;
  extracted_size_bytes: number;
  file_count: number;
  python_file_count: number;
  sample_files: string[];
  workspace_cleaned_up: boolean;
}

export interface HealthResponse {
  status: string;
  application: string;
}
