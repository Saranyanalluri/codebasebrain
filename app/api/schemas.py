from datetime import datetime
from pathlib import PureWindowsPath
import re
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator


TextName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
GitHubURL = re.compile(
    r"https://github\.com/(?P<owner>[A-Za-z0-9][A-Za-z0-9-]{0,38})/"
    r"(?P<repo>[A-Za-z0-9_.-]{1,100})",
    re.ASCII,
)


def safe_parts(path: str) -> tuple[str, ...]:
    parts = tuple(path.split("/"))
    for part in parts:
        if (
            part in {"", ".", ".."} or part[-1] in {".", " "}
            or PureWindowsPath(part).is_reserved()
            or any(ord(char) < 32 or char in '\\:<>"|?*' for char in part)
        ):
            raise ValueError("Use a relative path with safe, slash-separated components.")
    return parts


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LocalSource(StrictModel):
    kind: Literal["local"]
    path: Annotated[str, StringConstraints(min_length=1, max_length=400)]

    @field_validator("path")
    @classmethod
    def valid_path(cls, value):
        safe_parts(value)
        return value


class GitHubSource(StrictModel):
    kind: Literal["github"]
    url: Annotated[str, StringConstraints(min_length=1, max_length=180)]
    subdirectory: Annotated[str, StringConstraints(min_length=1, max_length=400)] | None = None

    @field_validator("url")
    @classmethod
    def public_github_url(cls, value):
        match = GitHubURL.fullmatch(value.rstrip("/")) if not value.endswith("//") else None
        if match is None:
            raise ValueError("Use an HTTPS GitHub repository URL without credentials, query or fragment.")
        repo = match["repo"].removesuffix(".git")
        if not repo or repo in {".", ".."}:
            raise ValueError("Specify a GitHub repository name.")
        safe_parts(repo)
        return f"https://github.com/{match['owner']}/{repo}.git"

    @field_validator("subdirectory")
    @classmethod
    def valid_subdirectory(cls, value):
        if value is not None:
            safe_parts(value)
        return value


Source = Annotated[LocalSource | GitHubSource, Field(discriminator="kind")]


class RepositoryCreate(StrictModel):
    name: TextName
    source: Source


class RepositoryRecord(RepositoryCreate):
    id: UUID
    owner_id: UUID | None = None
    created_at: datetime
    updated_at: datetime
    active_index_job_id: UUID | None = None
    last_job_id: UUID | None = None
    document_count: int = 0
    edge_count: int = 0


class ErrorDetail(BaseModel):
    location: list[str | int]
    message: str


class ProblemDetail(BaseModel):
    code: str
    message: str
    details: list[ErrorDetail] = Field(default_factory=list)


class ErrorResponse(BaseModel):
    error: ProblemDetail


JobStatus = Literal["queued", "running", "cancelling", "cancelled", "failed", "succeeded"]
ACTIVE_JOB_STATUSES = {"queued", "running", "cancelling"}
IndexMode = Literal["incremental", "full"]


class IndexRequest(StrictModel):
    mode: IndexMode = "incremental"


class IndexStats(BaseModel):
    mode: IndexMode
    fallback_reason: str | None
    source_revision: str | None
    added_files: int
    modified_files: int
    deleted_files: int
    renamed_files: int
    unchanged_files: int
    graph_files_rebuilt: int
    reused_documents: int
    embeddings_enabled: bool
    embedding_hits: int
    embedding_misses: int
    duration_seconds: float


class JobRecord(BaseModel):
    id: UUID
    repository_id: UUID
    status: JobStatus = "queued"
    stage: str = "queued"
    progress: int = Field(default=0, ge=0, le=100)
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    error: ProblemDetail | None = None
    requested_mode: IndexMode = "incremental"
    stats: IndexStats | None = None


class Page[T](BaseModel):
    items: list[T]
    total: int
    offset: int
    limit: int


class QueryRequest(StrictModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    top_k: int = Field(default=5, ge=1, le=10, strict=True)


class Symbol(BaseModel):
    document_id: int
    symbol_id: str | None = None
    qualified_name: str
    module_qualified_name: str | None = None
    type: str
    file: str
    line: int


class Citation(Symbol):
    end_line: int
    excerpt: str
    truncated: bool


class RetrievedSymbol(BaseModel):
    document_id: int
    symbol_id: str | None = None
    qualified_name: str
    module_qualified_name: str | None = None
    file: str
    line: int
    sources: list[str]
    final_score: float
    rrf_score: float
    identifier_score: float
    name_match_score: float
    entity_match_score: float
    evidence: dict[str, dict[str, Any]]
    explanation: list[str]


class DependencyEvidence(BaseModel):
    relation: Literal["CALLS", "IMPORTS", "INHERITS", "INHERITS_METHOD"]
    source: str
    target: str
    source_id: str
    target_id: str
    file: str
    line: int
    resolution: str | None


class EvidenceClaim(BaseModel):
    question: str
    kind: Literal["source", "definition", "dependency"]
    text: str
    citations: list[Citation]
    relationship: DependencyEvidence | None


class UnsupportedClaim(BaseModel):
    question: str
    reason: Literal["ambiguous_or_unknown_symbol", "unsupported_question", "insufficient_source_evidence",
                    "dependency_unverified", "clause_limit"]


class CitationCheckRequest(StrictModel):
    index_job_id: UUID
    citations: list[Citation] = Field(min_length=1, max_length=20)


class CitationCheck(BaseModel):
    document_id: int
    status: Literal["valid", "stale_snapshot", "document_not_found", "file_mismatch", "symbol_mismatch",
                    "citation_range", "excerpt_mismatch"]


class CitationCheckResponse(BaseModel):
    active_index_job_id: UUID
    checks: list[CitationCheck]


class QueryResponse(BaseModel):
    repository_id: UUID
    index_job_id: UUID
    question: str
    answer: str
    answer_truncated: bool
    primary_citation_document_id: int | None = None
    citations: list[Citation]
    results: list[RetrievedSymbol]
    evidence_status: Literal["answered", "partial", "abstained"]
    claims: list[EvidenceClaim]
    unsupported: list[UnsupportedClaim]


class QueryHistoryRecord(BaseModel):
    id: UUID
    repository_id: UUID
    index_job_id: UUID | None = None
    question: str
    top_k: int
    answer: str
    answer_truncated: bool = False
    primary_citation_document_id: int | None = None
    result_count: int = 0
    citation_count: int = 0
    created_at: datetime


class SavedAnswerCreate(StrictModel):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)] | None = None
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    answer: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32000)]
    answer_truncated: bool = False
    index_job_id: UUID | None = None
    query_history_id: UUID | None = None
    primary_citation_document_id: int | None = None
    citations: list[Citation] = Field(default_factory=list, max_length=20)


class SavedAnswerRecord(BaseModel):
    id: UUID
    repository_id: UUID
    index_job_id: UUID | None = None
    query_history_id: UUID | None = None
    title: str | None = None
    question: str
    answer: str
    answer_truncated: bool = False
    primary_citation_document_id: int | None = None
    citations: list[Citation] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class GraphNode(BaseModel):
    symbol_id: str
    qualified_name: str
    module_qualified_name: str | None = None
    type: str
    file: str
    line: int


class GraphEdge(BaseModel):
    source: str
    target: str
    type: str
    file: str | None = None
    line: int | None = None
    resolution: str | None = None
    member: str | None = None


class GraphResponse(BaseModel):
    index_job_id: UUID
    schema_version: int
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    total_edges: int
    offset: int
    limit: int


ImpactEvidence = Literal["static", "inferred"]
ImpactSnapshot = Literal["current", "previous"]
ImpactRelation = Literal["all", "callers"]


class ImpactChange(BaseModel):
    id: int
    kind: Literal["added", "modified", "renamed", "deleted"]
    before: GraphNode | None
    after: GraphNode | None
    evidence: Literal["git_diff", "snapshot"]
    pairing: Literal["file_rename", "matching_definition"] | None
    content_changed: bool


class ImpactChanges(Page[ImpactChange]):
    index_job_id: UUID
    baseline_available: bool
    base_revision: str | None
    revision: str | None
    source: Literal["git_diff", "snapshot"]


class ImpactRole(BaseModel):
    kind: Literal["endpoint", "test"]
    label: str
    line: int
    evidence: Literal["inferred"] = "inferred"


class ImpactTarget(BaseModel):
    symbol: GraphNode
    snapshot: ImpactSnapshot
    roles: list[ImpactRole]


class ImpactStep(BaseModel):
    dependent: GraphNode
    dependency: GraphNode
    relation: str
    evidence: ImpactEvidence
    file: str | None
    line: int | None
    resolution: str | None


class AffectedSymbol(ImpactTarget):
    classification: Literal["direct_caller", "transitive_caller", "static_dependency", "potential_impact"]
    evidence: ImpactEvidence
    path: list[ImpactStep]


class UnresolvedSite(BaseModel):
    owner: str
    line: int
    kind: Literal["dynamic_dispatch", "unresolved_call", "unresolved_import", "unresolved_base"]
    expression: str
    file: str
    snapshot: ImpactSnapshot


class ImpactResponse(BaseModel):
    index_job_id: UUID
    change: ImpactChange | None
    targets: list[ImpactTarget]
    affected: list[AffectedSymbol]
    recursive: bool
    truncated: bool
    unresolved: list[UnresolvedSite]
    unresolved_incomplete: bool


class HealthResponse(BaseModel):
    status: Literal["ok", "ready"]


Username = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=80, pattern=r"^[A-Za-z0-9_.-]+$")]


class UserRegister(StrictModel):
    username: Username
    password: Annotated[str, StringConstraints(min_length=8, max_length=128)]
    email: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=255)] | None = None
    display_name: TextName | None = None


class UserLogin(StrictModel):
    username: Username
    password: Annotated[str, StringConstraints(min_length=1, max_length=128)]


class UserRecord(BaseModel):
    id: UUID
    username: str
    email: str | None = None
    display_name: str | None = None
    is_active: bool = True
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    user: UserRecord
