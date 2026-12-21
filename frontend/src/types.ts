export type SourceSpec =
  | { kind: "local"; path: string }
  | { kind: "github"; url: string; subdirectory?: string | null };

export interface RepositoryRecord {
  id: string;
  name: string;
  source: SourceSpec;
  created_at: string;
  updated_at: string;
  active_index_job_id: string | null;
  last_job_id: string | null;
  document_count: number;
  edge_count: number;
}

export interface ProblemDetail {
  code: string;
  message: string;
  details: Array<{ location: Array<string | number>; message: string }>;
}

export type JobStatus =
  | "queued"
  | "running"
  | "cancelling"
  | "cancelled"
  | "failed"
  | "succeeded";

export type IndexMode = "incremental" | "full";

export interface IndexStats {
  mode: IndexMode;
  fallback_reason: string | null;
  source_revision: string | null;
  added_files: number;
  modified_files: number;
  deleted_files: number;
  renamed_files: number;
  unchanged_files: number;
  graph_files_rebuilt: number;
  reused_documents: number;
  embeddings_enabled: boolean;
  embedding_hits: number;
  embedding_misses: number;
  duration_seconds: number;
}

export interface JobRecord {
  id: string;
  repository_id: string;
  status: JobStatus;
  stage: string;
  progress: number;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  error: ProblemDetail | null;
  requested_mode: IndexMode;
  stats: IndexStats | null;
}

export interface Page<T> {
  items: T[];
  total: number;
  offset: number;
  limit: number;
}

export interface SymbolItem {
  document_id: number;
  symbol_id: string | null;
  qualified_name: string;
  module_qualified_name: string | null;
  type: string;
  file: string;
  line: number;
}

export interface Citation extends SymbolItem {
  end_line: number;
  excerpt: string;
  truncated: boolean;
}

export interface RetrievedSymbol {
  document_id: number;
  symbol_id: string | null;
  qualified_name: string;
  module_qualified_name: string | null;
  file: string;
  line: number;
  sources: string[];
  final_score: number;
  rrf_score: number;
  identifier_score: number;
  name_match_score: number;
  entity_match_score: number;
  explanation: string[];
}

export interface QueryResponse {
  repository_id: string;
  index_job_id: string;
  question: string;
  answer: string;
  answer_truncated: boolean;
  primary_citation_document_id: number | null;
  citations: Citation[];
  results: RetrievedSymbol[];
  evidence_status: "answered" | "partial" | "abstained";
  claims: Array<{
    question: string;
    kind: "source" | "definition" | "dependency";
    text: string;
    citations: Citation[];
    relationship: { relation: string; source: string; target: string; source_id: string; target_id: string;
                    file: string; line: number; resolution: string | null } | null;
  }>;
  unsupported: Array<{
    question: string;
    reason: "ambiguous_or_unknown_symbol" | "unsupported_question" | "insufficient_source_evidence" |
            "dependency_unverified" | "clause_limit";
  }>;
  query_id?: string | null;
}

export interface QueryHistoryRecord {
  id: string;
  repository_id: string;
  index_job_id: string | null;
  question: string;
  top_k: number;
  answer: string;
  answer_truncated: boolean;
  primary_citation_document_id: number | null;
  result_count: number;
  citation_count: number;
  created_at: string;
}

export interface SavedAnswerRecord {
  id: string;
  repository_id: string;
  index_job_id: string | null;
  query_history_id: string | null;
  title: string | null;
  question: string;
  answer: string;
  answer_truncated: boolean;
  primary_citation_document_id: number | null;
  citations: Citation[];
  created_at: string;
  updated_at: string;
}

export interface GraphNode {
  symbol_id: string;
  qualified_name: string;
  module_qualified_name: string | null;
  type: string;
  file: string;
  line: number;
}

export interface GraphEdge {
  source: string;
  target: string;
  type: string;
  file: string | null;
  line: number | null;
  resolution: string | null;
  member: string | null;
}

export interface GraphResponse {
  index_job_id: string;
  schema_version: number;
  nodes: GraphNode[];
  edges: GraphEdge[];
  total_edges: number;
  offset: number;
  limit: number;
}

export interface ImpactChange {
  id: number;
  kind: "added" | "modified" | "renamed" | "deleted";
  before: GraphNode | null;
  after: GraphNode | null;
  evidence: "git_diff" | "snapshot";
  pairing: "file_rename" | "matching_definition" | null;
  content_changed: boolean;
}

export interface ImpactChanges extends Page<ImpactChange> {
  index_job_id: string;
  baseline_available: boolean;
  base_revision: string | null;
  revision: string | null;
  source: "git_diff" | "snapshot";
}

export interface ImpactTarget {
  symbol: GraphNode;
  snapshot: "current" | "previous";
  roles: Array<{ kind: "endpoint" | "test"; label: string; line: number; evidence: "inferred" }>;
}

export interface ImpactResult {
  index_job_id: string;
  change: ImpactChange | null;
  targets: ImpactTarget[];
  affected: Array<ImpactTarget & {
    classification: "direct_caller" | "transitive_caller" | "static_dependency" | "potential_impact";
    evidence: "static" | "inferred";
    path: Array<{
      dependent: GraphNode;
      dependency: GraphNode;
      relation: string;
      file: string | null;
      line: number | null;
      resolution: string | null;
      evidence: "static" | "inferred";
    }>;
  }>;
  recursive: boolean;
  truncated: boolean;
  unresolved: Array<{
    owner: string; kind: string; expression: string; file: string; line: number; snapshot: "current" | "previous";
  }>;
  unresolved_incomplete: boolean;
}
