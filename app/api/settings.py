from dataclasses import dataclass
import logging
import os
from pathlib import Path
from urllib.parse import urlsplit

from sqlalchemy.engine import URL, make_url


@dataclass(frozen=True)
class Settings:
    data_dir: Path = Path("data/api")
    local_root: Path = Path("data/repositories")
    cors_origins: tuple[str, ...] = ()
    allowed_hosts: tuple[str, ...] = ("127.0.0.1", "localhost", "::1")
    log_level: str = "INFO"
    workers: int = 2
    max_pending_jobs: int = 8
    max_repositories: int = 50
    max_files: int = 2000
    max_entries: int = 15000
    max_file_bytes: int = 256 * 1024
    max_source_bytes: int = 16 * 1024 * 1024
    max_job_bytes: int = 128 * 1024 * 1024
    job_timeout: int = 180
    max_request_bytes: int = 16384
    github_enabled: bool = True
    index_embeddings: bool = False
    storage_backend: str = "auto"
    database_url: str | None = None
    db_host: str = "127.0.0.1"
    db_port: int = 3306
    db_name: str | None = None
    db_user: str | None = None
    db_password: str | None = None
    db_pool_size: int = 5
    db_max_overflow: int = 10
    db_pool_recycle: int = 1800
    db_pool_timeout: int = 30
    db_echo: bool = False
    auth_enabled: bool = False
    auth_secret: str | None = None
    auth_token_ttl_seconds: int = 86400

    def __post_init__(self):
        data_dir = self.data_dir.resolve()
        local_root = self.local_root.resolve()
        if data_dir.is_relative_to(local_root) or local_root.is_relative_to(data_dir):
            raise ValueError("API data and allowed source directories must be separate.")
        object.__setattr__(self, "data_dir", data_dir)
        object.__setattr__(self, "local_root", local_root)
        for origin in self.cors_origins:
            parts = urlsplit(origin)
            if (
                parts.scheme not in {"http", "https"} or not parts.hostname
                or parts.path or parts.query or parts.fragment or parts.username is not None
                or "*" in origin
            ):
                raise ValueError("CORS origins must be explicit HTTP or HTTPS origins.")
        if not self.allowed_hosts or any("*" in host for host in self.allowed_hosts):
            raise ValueError("Use explicit API hostnames or IP addresses.")
        if self.log_level not in logging.getLevelNamesMapping():
            raise ValueError("Invalid API log level.")
        backend = self.storage_backend.lower()
        if backend not in {"auto", "json", "mysql"}:
            raise ValueError("storage_backend must be auto, json, or mysql.")
        object.__setattr__(self, "storage_backend", backend)
        for field in (
            "workers", "max_pending_jobs", "max_repositories", "max_files", "max_entries",
            "max_file_bytes", "max_source_bytes", "max_job_bytes", "job_timeout", "max_request_bytes",
            "db_pool_size", "db_pool_recycle", "db_pool_timeout", "auth_token_ttl_seconds",
        ):
            if getattr(self, field) < 1:
                raise ValueError(f"{field} must be positive.")
        if not (1 <= self.db_port <= 65535):
            raise ValueError("db_port must be between 1 and 65535.")
        if self.db_max_overflow < 0:
            raise ValueError("db_max_overflow must be non-negative.")
        if self.resolved_storage_backend() == "mysql" and self.build_database_url() is None:
            raise ValueError(
                "MySQL storage requires CODEBASEBRAIN_DATABASE_URL or CODEBASEBRAIN_DB_NAME and CODEBASEBRAIN_DB_USER."
            )

    def resolved_storage_backend(self) -> str:
        if self.storage_backend != "auto":
            return self.storage_backend
        if self.database_url or (self.db_name and self.db_user):
            return "mysql"
        return "json"

    def build_database_url(self) -> URL | None:
        if self.database_url:
            parsed = make_url(self.database_url)
            if not parsed.drivername.startswith("mysql"):
                raise ValueError("CODEBASEBRAIN_DATABASE_URL must use a mysql dialect (e.g. mysql+pymysql://).")
            return parsed
        if self.db_name and self.db_user:
            return URL.create(
                drivername="mysql+pymysql",
                username=self.db_user,
                password=self.db_password,
                host=self.db_host,
                port=self.db_port,
                database=self.db_name,
                query={"charset": "utf8mb4"},
            )
        return None

    @classmethod
    def from_env(cls):
        defaults = cls()
        prefix = "CODEBASEBRAIN_"
        values = {}
        int_fields = {
            "workers", "max_pending_jobs", "max_repositories", "max_files", "max_entries",
            "max_file_bytes", "max_source_bytes", "max_job_bytes", "job_timeout", "max_request_bytes",
            "db_port", "db_pool_size", "db_max_overflow", "db_pool_recycle", "db_pool_timeout",
            "auth_token_ttl_seconds",
        }
        bool_fields = {"github_enabled", "index_embeddings", "db_echo", "auth_enabled"}
        uppercase_fields = {"log_level"}
        for field, default in vars(defaults).items():
            value = os.getenv(prefix + field.upper())
            if value is None or value == "":
                continue
            if isinstance(default, Path):
                values[field] = Path(value)
            elif isinstance(default, tuple):
                values[field] = tuple(origin.strip() for origin in value.split(",") if origin.strip())
            elif field in bool_fields:
                if value.lower() not in {"true", "false", "1", "0"}:
                    raise ValueError(f"{prefix}{field.upper()} must be true or false.")
                values[field] = value.lower() in {"true", "1"}
            elif field in int_fields:
                values[field] = int(value)
            elif field in uppercase_fields:
                values[field] = value.upper()
            else:
                values[field] = value
        return cls(**values)
