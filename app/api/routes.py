from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Path, Query, Request, Response

from app.api.errors import ApiProblem
from app.api.schemas import (
    Citation, CitationCheckRequest, CitationCheckResponse, ErrorResponse, GraphResponse, ImpactChanges, ImpactRelation, ImpactResponse,
    IndexRequest, JobRecord, Page, QueryHistoryRecord, QueryRequest,
    QueryResponse, RepositoryCreate, RepositoryRecord, SavedAnswerCreate, SavedAnswerRecord, Symbol,
    TokenResponse, UserLogin, UserRecord, UserRegister,
)
from app.api.service import RepositoryService


router = APIRouter(
    prefix="/api/v1",
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        413: {"model": ErrorResponse},
        415: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)


def service(request: Request):
    return request.app.state.service


Service = Annotated[RepositoryService, Depends(service)]


def current_user(
    backend: Service,
    authorization: Annotated[str | None, Header()] = None,
) -> UserRecord | None:
    if not backend.settings.auth_enabled:
        return None
    if not authorization or not authorization.startswith("Bearer "):
        raise ApiProblem(401, "auth_required", "Authentication credentials were not provided.")
    token = authorization[len("Bearer "):].strip()
    if not token:
        raise ApiProblem(401, "auth_required", "Authentication credentials were not provided.")
    return backend.authenticate_token(token)


def current_owner(user: Annotated[UserRecord | None, Depends(current_user)]) -> UUID | None:
    return user.id if user is not None else None


OwnerId = Annotated[UUID | None, Depends(current_owner)]
Offset = Annotated[int, Query(ge=0, le=1000000)]
Limit = Annotated[int, Query(ge=1, le=100)]
SymbolQuery = Annotated[str, Query(max_length=200)]


@router.post("/auth/register", response_model=TokenResponse, status_code=201, tags=["Auth"])
def register_user(payload: UserRegister, backend: Service):
    return backend.register_user(payload)


@router.post("/auth/login", response_model=TokenResponse, tags=["Auth"])
def login_user(payload: UserLogin, backend: Service):
    return backend.login_user(payload)


@router.get("/auth/me", response_model=UserRecord, tags=["Auth"])
def me(user: Annotated[UserRecord | None, Depends(current_user)]):
    if user is None:
        raise ApiProblem(404, "auth_disabled", "Authentication is disabled on this server.")
    return user


@router.post("/repositories", response_model=RepositoryRecord, status_code=201, tags=["Repositories"])
def register(payload: RepositoryCreate, response: Response, backend: Service, owner_id: OwnerId):
    repository = backend.register(payload, owner_id=owner_id)
    response.headers["Location"] = f"/api/v1/repositories/{repository.id}"
    return repository


@router.get("/repositories", response_model=Page[RepositoryRecord], tags=["Repositories"])
def repositories(backend: Service, owner_id: OwnerId, offset: Offset = 0, limit: Limit = 20):
    return backend.repositories(offset, limit, owner_id=owner_id)


@router.get("/repositories/{repo_id}", response_model=RepositoryRecord, tags=["Repositories"])
def repository(repo_id: UUID, backend: Service, owner_id: OwnerId):
    return backend.repository(repo_id, owner_id=owner_id)


@router.delete("/repositories/{repo_id}", status_code=204, response_class=Response, tags=["Repositories"])
def delete_repository(repo_id: UUID, backend: Service, owner_id: OwnerId):
    backend.delete(repo_id, owner_id=owner_id)
    return Response(status_code=204)


@router.post("/repositories/{repo_id}/jobs", response_model=JobRecord, status_code=202, tags=["Indexing"])
def start_job(repo_id: UUID, response: Response, backend: Service, owner_id: OwnerId, request: IndexRequest | None = None):
    job = backend.start_job(repo_id, owner_id=owner_id, mode=request.mode if request else "incremental")
    response.headers["Location"] = f"/api/v1/jobs/{job.id}"
    return job


@router.get("/repositories/{repo_id}/jobs", response_model=Page[JobRecord], tags=["Indexing"])
def jobs(repo_id: UUID, backend: Service, owner_id: OwnerId, offset: Offset = 0, limit: Limit = 20):
    return backend.jobs(repo_id, offset, limit, owner_id=owner_id)


@router.get("/jobs/{job_id}", response_model=JobRecord, tags=["Indexing"])
def job(job_id: UUID, backend: Service, owner_id: OwnerId):
    return backend.job(job_id, owner_id=owner_id)


@router.post("/jobs/{job_id}/cancel", response_model=JobRecord, status_code=202, tags=["Indexing"])
def cancel_job(job_id: UUID, backend: Service, owner_id: OwnerId):
    return backend.cancel(job_id, owner_id=owner_id)


@router.post("/repositories/{repo_id}/query", response_model=QueryResponse, tags=["Search"])
def ask(repo_id: UUID, request: QueryRequest, response: Response, backend: Service, owner_id: OwnerId):
    query_id, result = backend.query(repo_id, request, owner_id=owner_id)
    response.headers["X-Query-Id"] = str(query_id)
    return result


@router.get("/repositories/{repo_id}/queries", response_model=Page[QueryHistoryRecord], tags=["Search"])
def query_history(repo_id: UUID, backend: Service, owner_id: OwnerId, offset: Offset = 0, limit: Limit = 20):
    return backend.query_history(repo_id, offset, limit, owner_id=owner_id)


@router.get("/queries/{query_id}", response_model=QueryHistoryRecord, tags=["Search"])
def get_query(query_id: UUID, backend: Service, owner_id: OwnerId):
    return backend.get_query_history(query_id, owner_id=owner_id)


@router.delete("/queries/{query_id}", status_code=204, response_class=Response, tags=["Search"])
def delete_query(query_id: UUID, backend: Service, owner_id: OwnerId):
    backend.delete_query_history(query_id, owner_id=owner_id)
    return Response(status_code=204)


@router.post(
    "/repositories/{repo_id}/saved-answers",
    response_model=SavedAnswerRecord,
    status_code=201,
    tags=["Saved Answers"],
)
def save_answer(repo_id: UUID, payload: SavedAnswerCreate, response: Response, backend: Service, owner_id: OwnerId):
    saved = backend.save_answer(repo_id, payload, owner_id=owner_id)
    response.headers["Location"] = f"/api/v1/saved-answers/{saved.id}"
    return saved


@router.get(
    "/repositories/{repo_id}/saved-answers",
    response_model=Page[SavedAnswerRecord],
    tags=["Saved Answers"],
)
def saved_answers(repo_id: UUID, backend: Service, owner_id: OwnerId, offset: Offset = 0, limit: Limit = 20):
    return backend.saved_answers(repo_id, offset, limit, owner_id=owner_id)


@router.get("/saved-answers/{answer_id}", response_model=SavedAnswerRecord, tags=["Saved Answers"])
def get_saved_answer(answer_id: UUID, backend: Service, owner_id: OwnerId):
    return backend.get_saved_answer(answer_id, owner_id=owner_id)


@router.delete("/saved-answers/{answer_id}", status_code=204, response_class=Response, tags=["Saved Answers"])
def delete_saved_answer(answer_id: UUID, backend: Service, owner_id: OwnerId):
    backend.delete_saved_answer(answer_id, owner_id=owner_id)
    return Response(status_code=204)


@router.get("/repositories/{repo_id}/symbols", response_model=Page[Symbol], tags=["Search"])
def symbols(repo_id: UUID, backend: Service, owner_id: OwnerId, q: SymbolQuery = "", offset: Offset = 0, limit: Limit = 20):
    _, engine = backend.active_index(repo_id, owner_id=owner_id)
    return engine.symbols(q.strip(), offset, limit)


@router.get("/repositories/{repo_id}/symbols/{document_id}/source", response_model=Citation, tags=["Search"])
def source(
    repo_id: UUID, document_id: Annotated[int, Path(ge=0)], backend: Service, owner_id: OwnerId,
    index_job_id: UUID | None = None,
):
    active_job_id, engine = backend.active_index(repo_id, owner_id=owner_id)
    if index_job_id is not None and active_job_id != index_job_id:
        raise ApiProblem(409, "index_changed", "The index changed. Run the query again to refresh citations.")
    return engine.citation(document_id)


@router.post("/repositories/{repo_id}/citations/verify", response_model=CitationCheckResponse, tags=["Search"])
def verify_citations(repo_id: UUID, payload: CitationCheckRequest, backend: Service, owner_id: OwnerId):
    return backend.verify_citations(repo_id, payload, owner_id)


@router.get("/repositories/{repo_id}/graph", response_model=GraphResponse, tags=["Search"])
def graph(
    repo_id: UUID, backend: Service, owner_id: OwnerId,
    symbol_id: Annotated[str | None, Query(min_length=1, max_length=2048)] = None,
    offset: Offset = 0, limit: Limit = 50,
):
    job_id, engine = backend.active_index(repo_id, owner_id=owner_id)
    return engine.graph(job_id, symbol_id, offset, limit)


@router.get("/repositories/{repo_id}/impact/changes", response_model=ImpactChanges, tags=["Impact"])
def impact_changes(repo_id: UUID, backend: Service, owner_id: OwnerId, offset: Offset = 0, limit: Limit = 30,
                   index_job_id: UUID | None = None):
    job, impact = backend.impact_index(repo_id, owner_id, index_job_id)
    return {"index_job_id": job, **impact.changes(offset, limit)}


@router.get("/repositories/{repo_id}/impact", response_model=ImpactResponse, tags=["Impact"])
def analyze_impact(
    repo_id: UUID, backend: Service, owner_id: OwnerId,
    symbol_id: Annotated[str | None, Query(min_length=1, max_length=2048)] = None,
    change_id: Annotated[int | None, Query(ge=0, le=1_000_000)] = None,
    depth: Annotated[int, Query(ge=1, le=10)] = 4,
    limit: Limit = 30, relation: ImpactRelation = "all", index_job_id: UUID | None = None,
):
    if (symbol_id is None) == (change_id is None):
        raise ApiProblem(422, "invalid_impact_target", "Select exactly one symbol or change.")
    job, impact = backend.impact_index(repo_id, owner_id, index_job_id)
    try:
        result = impact.analyze(symbol_id=symbol_id, change_id=change_id, depth=depth, limit=limit, relation=relation)
    except KeyError as error:
        raise ApiProblem(404, "impact_target_not_found", "The impact target was not found in this index.") from error
    return {"index_job_id": job, **result}
