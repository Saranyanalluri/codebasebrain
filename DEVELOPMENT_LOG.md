# Development log

## 2026-12-20 — Public ingestion release checks

- Extended the GitHub form regression to change the repository URL while a previous subdirectory is still filled. The deployed browser cleared the value and indexed GNM from its root, verified its citation and call graph, and captured the new README screenshot. Requests also indexed from its root through the browser.
- FastAPI hit `file_size_limit` at the default 256 KiB, including when scoped to `fastapi/`. Diagnostics identified `fastapi/routing.py`. A disposable Docker API indexed the full root with a 512 KiB per-file cap and verified symbol search and source citations. Compose now forwards this existing setting while preserving the 256 KiB default.
- PyTorch returned `job_size_limit` at an isolated 16 MiB staging budget, created zero documents and edges, and left readiness healthy. The README records times, counts, and sampled memory or cgroup high-water marks. All scenarios used static source analysis.
- Re-ran 36 backend and four browser tests, the frontend production build, the Git secret/ignore review, npm audit, and PyPI advisory checks for 32 deployed/optional Python package versions. No credential matches or active advisories appeared in the checked scope. The published v1.0.0 tag was preserved.

## 2026-12-20 — GNM GitHub ingestion

- Captured the released frontend's actual request carrying `src/flask` for the uppercase GNM URL. Reproduced `no_python_source` at snapshotting in an isolated container using the release image. The same clone and archive pipeline indexed successfully with a blank subdirectory. The repository-relative prefix filter, rather than recursive discovery, name casing, resource limits, AST parsing, or the Docker filesystem, accounted for the rejected files.
- Removed the Flask-only prefill and reset the optional subdirectory after registration. A missing explicit directory now returns `subdirectory_not_found`. Job logs report discovered, accepted, excluded, and failed files with reason counts and bounded rejection examples. Failed job details are also visible in the UI. AST parse failures can count as accepted during snapshotting and failed during indexing.
- The rebuilt Docker API found 309 files in GNM. The invalid scope excluded all 309; the root accepted all 309. Verified 4,258 documents, 11,765 edges, and citation, symbol, and call-edge lookups in prediction and shape. GNM was neither installed nor executed.
- Verified all 36 backend tests including live MySQL, four Playwright tests, the production frontend build, and the unchanged 9/9 Recall@5 and 8/9 answer checks across Flask, Click, and Jinja. The local Compose deployment is healthy with the fix.

## 2026-12-20 — v1.0.0 release verification

- Ran the 35-test backend regression suite, including six tests on dedicated MySQL, a production frontend build, and all three Playwright tests against the authenticated Compose deployment.
- Captured two screenshots from the browser workflow. Verified a full Compose stop/start without removing volumes and re-read the same repository, index, query history, saved citation metadata, and dependency graph afterward.
- Checked the release candidates, staged content, and 88 reachable history blobs for secret signatures and the current local credentials. Found no matches. The npm audit found zero advisories. The initial PyPI check flagged pip 25.0.1. Rebuilt with pip 26.3.1 and found zero active advisories across the 32 checked versions.
- Added the placeholder-only environment template, installation and architecture documentation, and the bundled Flask fixture's upstream license notice.

## 2026-12-20 — Phase 6 verification

- Connected browser registration and sign-in to the existing auth and ownership API. Both Vite and Nginx now preserve the browser host, and cited source and graph inspection use the same index version.
- Added Playwright coverage for sign-in loading and error states, auth-disabled deployments, and the real authenticated workflow through indexing, cited answers, saved history, graph inspection, and signing in again. CI now runs the browser suite against Compose.
- Added Compose readiness checks for MySQL, FastAPI, and Nginx. Verified all three services healthy and all three browser tests passing against the local stack with MySQL 8.0.46.
- Re-ran the frontend production build, the three browser tests against Vite and an isolated API, all 35 backend tests including the six live MySQL tests, the local API smoke test, Python compilation, and `git diff --check`. Hosted CI remains unverified.

## 2026-12-19 — Phases 4, 5, and 6

- **Phase 4 (Frontend):** Built React 19 + TypeScript + Tailwind CSS v4 SPA under `frontend/` covering repository registration/deletion, indexing job progress/cancellation, grounded Q&A with primary & evidence citations, symbol search, graph edge explorer, query history, and saved answers.
- **Phase 5 (Authentication & security):** Added `app/api/auth.py` (PBKDF2-HMAC-SHA256 password hashing and HMAC-SHA256 bearer tokens), Alembic migration `0002_user_auth_columns`, `/api/v1/auth/{register,login,me}` endpoints, per-user repository ownership enforcement (`CODEBASEBRAIN_AUTH_ENABLED`), and security response headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`).
- **Phase 6 (Deployment & CI/CD):** Added `Dockerfile`, `frontend/Dockerfile`, `frontend/nginx.conf`, `docker-compose.yml`, `.dockerignore`, and updated `.github/workflows/tests.yml` to run live MySQL 8.0 integration tests and frontend builds.

## 2026-12-19 — Phase 3

- Extended the `Catalog` persistence protocol in `app/api/storage.py` with domain-level repository, indexing job, query history, saved answer, and user operations, keeping `JsonCatalog` (`read`/`save`/`open`) thread-safe and backward-compatible.
- Implemented normalized SQLAlchemy 2.0 ORM models under `app/api/db/models.py` (`users`, `repositories`, `indexing_jobs`, `query_history`, `saved_answers`, `saved_answer_citations`) with InnoDB `utf8mb4`, primary/foreign keys, cascade rules, unique constraints (`uq_repositories_source_key`, `uq_saved_answer_citation_order`), and check constraints.
- Added `MySqlCatalog` (`app/api/db/catalog.py`) and `session_scope` (`app/api/db/session.py`) with connection pooling (`pool_pre_ping`, configurable pool size/overflow/recycle/timeout), transactional rollback handling, `with_for_update()` locking, joins/eager loading, and materialized `keep_ids` for MySQL-compatible job history pruning.
- Added Alembic configuration (`alembic.ini`, `alembic/env.py`) and migrations `0001_initial_schema.py` and `0002_user_auth_columns.py`, plus `app/api/db/migrate_json.py` for idempotent JSON-to-MySQL migration with `--dry-run` support.
- Added `GET /repositories/{id}/queries`, `GET/DELETE /queries/{query_id}`, `POST/GET /repositories/{id}/saved-answers`, and `GET/DELETE /saved-answers/{answer_id}`, returning `X-Query-Id` on `POST /repositories/{id}/query` to preserve `QueryResponse` compatibility.
- Provisioned an isolated local MySQL 8.0.45 instance on `127.0.0.1:3307` (`.local/mysql`, gitignored) with dedicated `codebasebrain` / `codebasebrain_test` databases and restricted `cb_app` / `cb_test` users, without modifying `MySQL80`.

### Verification

| Check | Observed result |
| --- | --- |
| `.\.venv\Scripts\python.exe -m unittest discover -v` (with `CODEBASEBRAIN_TEST_MYSQL_URL`) | **35 passed** (including all 6 live MySQL integration tests and 2 auth/ownership tests) |
| `.\.venv\Scripts\python.exe -m tests.live_api_smoke` | Passed (404 documents, 656 edges, citation `app.py:995-1022`, deleted cleanly) |
| `cd frontend && npm run build` | Passed (`tsc -b && vite build`, 0 errors) |
| `.\.venv\Scripts\python.exe -m compileall -q app tests alembic` | Passed |
| `git diff --check` | Passed |

## 2026-12-19 — Phase 2

- Added the local FastAPI service under `app/api` with versioned repository, job, query, symbol and graph routes, shared Pydantic schemas, and structured error responses. The CLI and service use the same indexer, retriever, context builder, and answer generator.
- Established the file-backed catalog boundary for Phase 3. The catalog uses atomic replacement and a process lease. An indexing job works in a separate staging directory, then publishes a complete index and updates the catalog pointer. Startup records interrupted jobs and reconciles abandoned artifacts.
- Added local source containment checks, public HTTPS GitHub clone validation, Python-only snapshots, request/file/entry limits, job timeouts and cancellation, and trusted host/origin controls. The API runs locally under a single process. Authentication and user-level policy remain Phase 5 work.
- Kept deterministic answers local. Query responses retain retrieval ranks and include versioned line excerpts. The answer generator now surfaces its primary control-flow document so the leading citation matches the generated explanation.
- Corrected Windows file identity checks during snapshotting and read-only Git artifact cleanup. The final public-clone smoke verified that the job workspace and deleted index were removed.

### Verification

| Check | Observed result |
| --- | --- |
| `python -m unittest discover -v` | 23 passed, including the 12 original tests |
| `python -m tests.live_api_smoke` | Loopback local ingestion, 404 documents, 656 edges, primary citation `app.py:995-1022`, successful graph lookup and deletion |
| `python -m tests.live_api_smoke --github https://github.com/pallets/flask --subdirectory src/flask` | Fresh public clone, 404 documents, 656 edges, primary citation `app.py:1023-1054` at the remote snapshot, successful graph lookup and deletion |
| CLI lexical dispatch sample | Answer cites `Flask.full_dispatch_request` at `app.py:995` |
| `git diff --check` and Python compilation | Passed |

Phase 1's rank regression and unresolved Jinja named-template check remain open. The Phase 3 MySQL work can use the service contracts for repository and job metadata. Retrieval index storage remains file-based.

## 2026-12-19 — Phase 1

- Used the existing source document builder and index publishing command. Added a version 2 graph with deterministic IDs based on repository-relative file, line, and definition. Kept short names in documents for compatibility and added module-qualified names for retrieval and citations.
- Resolved in-tree imports and re-exports before following function calls or inheritance. Retained syntactic dependencies from conditional imports and distinguished module bindings, declared receivers, and declared bases on call edges.
- Kept receiver dispatch conservative. The resolver skips unknown receiver expressions, competing overrides, ambiguous definitions, and methods shadowed by instance assignments. It makes no claim about runtime dispatch outside the analyzed tree.
- Used the symbol ID from graph retrieval through context assembly and path evidence. Kept the original graph reader behavior for the bundled legacy format and the name-only call export for unambiguous legacy consumers.
- Preserved the direct lexical signal in module-aware ranking and stopped ordinary words such as `command` from being treated as explicit symbol references. Kept the existing Flask-specific request-dispatch explanation.

### Local checks

| Command | Observed result |
| --- | --- |
| `python -m unittest discover -v` | 12 passed, including the original 8 tests |
| `python -m compileall -q app tests` | Passed |
| `git diff --check` | Passed |
| `python -m tests.benchmark_engine` | Legacy and module-aware Recall@5 9/9. Answer checks 8/9 each. MRR@5 0.889 legacy and 0.833 module-aware. |
| Flask hybrid evaluation on bundled and rebuilt indexes with cached MiniLM | Recall@5 5/5 each. MRR@5 0.667 bundled and 0.650 rebuilt. |

The lexical benchmark builds both index formats from Flask checkout `d318b683`, Click 8.5.0, and Jinja 3.1.6. It matches both symbol and file for retrieval. Each answer passes only when it includes the expected symbol, source file citation, and two facts derived from the indexed implementation. Flask request dispatch moved from rank 1 to 2 in the lexical comparison. In the hybrid comparison, URL registration moved from rank 3 to 4 and the other four ranks held. Those rank changes and the shared miss on Jinja's named-template question are open retrieval and answer-selection work.

The existing bundled index files and environment configuration were preserved. Live provider calls and hosted CI were outside this phase's verification. The FastAPI, MySQL, frontend, authentication, and deployment phases remain pending.
