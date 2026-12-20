from contextlib import asynccontextmanager
import logging
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers
from starlette.exceptions import HTTPException

from app.api.db.catalog import MySqlCatalog
from app.api.errors import ApiProblem
from app.api.routes import router
from app.api.schemas import ErrorResponse, HealthResponse, ProblemDetail
from app.api.service import RepositoryService
from app.api.settings import Settings
from app.api.storage import IndexFiles, JsonCatalog


logger = logging.getLogger(__name__)


def error_response(status, code, message, details=(), headers=None):
    error = ErrorResponse(error=ProblemDetail(code=code, message=message, details=list(details)))
    return JSONResponse(error.model_dump(mode="json"), status_code=status, headers=headers)


class RequestGuard:
    def __init__(self, app, settings: Settings):
        self.app = app
        self.settings = settings

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        host = headers.get("host", "")
        try:
            authority = urlsplit(f"//{host}")
            valid_authority = (
                authority.netloc == host and authority.username is None
                and (authority.port is None or authority.port > 0)
                and len(headers.getlist("host")) == 1
            )
            hostname = authority.hostname if valid_authority else None
        except ValueError:
            hostname = None
        if hostname not in self.settings.allowed_hosts:
            await error_response(400, "invalid_host", "Request host is not allowed.")(scope, receive, send)
            return
        origin = headers.get("origin")
        method = scope["method"]
        if method in {"POST", "DELETE"} and origin and (
            origin != f"{scope['scheme']}://{host}" and origin not in self.settings.cors_origins
        ):
            await error_response(403, "invalid_origin", "Request origin is not allowed.")(scope, receive, send)
            return
        if method != "POST":
            await self.app(scope, receive, send)
            return

        path = scope["path"].rstrip("/")
        if (
            path in {"/api/v1/repositories", "/api/v1/auth/register", "/api/v1/auth/login"}
            or path.endswith("/query")
            or path.endswith("/saved-answers")
        ):
            media_type = headers.get("content-type", "").split(";", 1)[0].strip().lower()
            if media_type != "application/json":
                await error_response(415, "invalid_content_type", "Send an application/json body.")(
                    scope, receive, send,
                )
                return
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > self.settings.max_request_bytes:
                await error_response(413, "request_too_large", "Request body exceeds the configured size limit.")(
                    scope, receive, send,
                )
                return
            body.extend(chunk)
            if not message.get("more_body"):
                break
        delivered = False

        async def replay():
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        async def send_with_security_headers(message):
            if message["type"] == "http.response.start":
                resp_headers = list(message.get("headers", []))
                resp_headers.extend([
                    (b"x-content-type-options", b"nosniff"),
                    (b"x-frame-options", b"DENY"),
                    (b"referrer-policy", b"strict-origin-when-cross-origin"),
                ])
                message = {**message, "headers": resp_headers}
            await send(message)

        await self.app(scope, replay, send_with_security_headers)


def build_catalog(settings: Settings):
    if settings.resolved_storage_backend() == "mysql":
        return MySqlCatalog(settings)
    return JsonCatalog(settings.data_dir)


def create_app(settings: Settings | None = None):
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app):
        logging.basicConfig(level=logging.WARNING)
        logging.getLogger("app.api").setLevel(settings.log_level)
        catalog = build_catalog(settings)
        with catalog.open():
            backend = RepositoryService(settings, catalog, IndexFiles(settings.data_dir))
            app.state.service = backend
            app.state.ready = True
            try:
                yield
            finally:
                app.state.ready = False
                backend.close()

    app = FastAPI(
        title="CodebaseBrain API",
        version="1.0.0",
        description="Index Python source and query its code graph and source evidence.",
        lifespan=lifespan,
    )
    app.state.ready = False
    app.add_middleware(RequestGuard, settings=settings)
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(settings.cors_origins),
            allow_methods=["GET", "POST", "DELETE"],
            allow_headers=["Content-Type", "Authorization"],
            expose_headers=["Location", "X-Query-Id"],
        )

    @app.exception_handler(ApiProblem)
    async def api_problem_handler(_request, error):
        return error_response(error.status, error.code, error.message)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(_request, error):
        details = [{"location": list(item["loc"]), "message": item["msg"]} for item in error.errors()]
        return error_response(422, "validation_error", "Request validation failed.", details)

    @app.exception_handler(HTTPException)
    async def http_error_handler(_request, error):
        code = {404: "route_not_found", 405: "method_not_allowed"}.get(error.status_code, "http_error")
        return error_response(error.status_code, code, str(error.detail), headers=error.headers)

    @app.exception_handler(Exception)
    async def unexpected_error_handler(request, error):
        logger.error("Unexpected API failure during %s", request.method, exc_info=error)
        return error_response(500, "internal_error", "The request could not be completed.")

    @app.get("/health", response_model=HealthResponse, tags=["Health"])
    def health():
        return {"status": "ok"}

    @app.get("/ready", response_model=HealthResponse, tags=["Health"], responses={503: {"model": ErrorResponse}})
    def readiness(request: Request):
        if not request.app.state.ready or not request.app.state.service.health_check():
            raise ApiProblem(503, "not_ready", "The API catalog is not ready.")
        return {"status": "ready"}

    app.include_router(router)
    return app


app = create_app()
