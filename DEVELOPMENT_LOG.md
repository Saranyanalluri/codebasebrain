# Development log

## 2026-12-21 — v1.5.0 final development release

- Completed all 11 development phases. CodebaseBrain enters maintenance mode for corrections, security and dependency updates, and documentation.
- Reviewed the Phase 11 diff, provenance, and deployment evidence against `v1.4.0` (`112161d`). Added the contributors' MIT license and README badge. Preserved the upstream Flask notice and bundled index artifacts.
- Reused 60 passing backend tests including six live MySQL tests, five Playwright tests against isolated Compose, the production frontend build, and the verified Phase 11 captures. The final release record and hosted checks are linked from [STATE.md](STATE.md#v150--development-complete-maintenance-mode).

## 2026-12-21 — Phase 11 product polish

- Reviewed the sign-in and repository workspace controls across onboarding, Q&A, source and graph inspection, impact, jobs, and history. Repository switches now discard late responses from the old context. Job polling uses a single in-flight request and refreshes the active snapshot. Forms have explicit labels and bounds, graph and symbol results can be paged, citations display source line numbers, and destructive actions require confirmation and report failures.
- Tested keyboard repository selection, error recovery, and no horizontal overflow at 320 px. Ran the authenticated browser journey with registration and sign-in, local ingestion, cited answers, saved answers and query history, symbol search, a scoped dependency graph, impact paths, incremental indexing, full rebuild, partial answers, and abstention. Captured the README screenshots from the deployed UI.
- Reviewed authentication, ownership, source path and archive checks, job limits, and local secret handling. Git child processes now exclude `CODEBASEBRAIN_` and `MYSQL_` environment settings. Added a regression test for this boundary. The secret scan found no matches across 136 tracked and unignored paths, the staged diff, and 292 reachable history blobs. npm reported zero advisories. PyPI reported zero active findings across 58 installed backend and optional model versions and all 28 package versions in the freshly built API image.
- Verified a fresh local clone with the Phase 11 worktree overlaid, three healthy Compose services, separate credentials and test schema, 60 passing backend tests including live MySQL, five passing Playwright checks, a production build, and the original lexical benchmark (9/9 Recall@5, 0.889 MRR@5, and 9/9 answer checks in each format). The isolated stack was stopped with its volumes retained. No schema changes, new dependencies, or hosted publication.

## 2026-12-21 — v1.4.0 release preparation

- Confirmed v1.3.0 was published and its hosted tag check passed at `ef3e2a1`. Rebuilt the pinned Flask source locally and replayed the five-query hybrid comparison. Both formats reached 5/5 Recall@5. URL registration was fourth in the rebuild and third in the bundle, leaving MRR at 0.6500 versus 0.6667.
- Traced the missed Requests caller to `Session.__enter__`, which returns `self` in the reviewed snapshot. A safe generalization requires tracking context-manager return values and scoped bindings, so the relationship remains unresolved. The README records the missing independent reviewer sign-off, held-out tie, and slower GNM full-build sample.
- The release scan found no matches for the checked secret signatures or local credential values across 132 tracked and unignored paths, the staged diff, and 270 reachable history blobs. npm found zero advisories, and PyPI reported zero active advisories across 58 installed backend and optional model package versions. Local credentials, environments, caches, and generated builds remain ignored.
- Bumped the frontend and OpenAPI versions to 1.4.0. Release results are recorded in [GitHub releases](https://github.com/Saranyanalluri/codebasebrain/releases/tag/v1.4.0) and [hosted CI](https://github.com/Saranyanalluri/codebasebrain/actions/workflows/tests.yml?query=branch%3Av1.4.0).

## 2026-12-21 — Phase 10 benchmarking and performance optimization

- Traced Flask request dispatch losing first place to a second BM25 rank bonus in the module-aware lexical path. Added a constrained first-page reranker for explicit graph subjects and competing methods of the same owner. An earlier broader change hurt development Jinja ranking and was dropped. Original Flask/Click/Jinja benchmark results are now 0.889 MRR@5, 9/9 Recall@5, and 9/9 answer checks in both index formats. Semantic-enabled product ranking was preserved.
- Froze 40 development and 60 held-out source-reviewed questions covering Flask, Requests, Jinja, FastAPI, and GNM. The lexical reranker raised development MRR@5 from 0.9250 to 0.9500. Held-out symbol-aware and reranked results tied at 1.0000 MRR@5 and 30/30 Recall@5. Each mode had 39/39 supported claims, 68/68 valid citations, 0/30 false acceptances, and 29/30 answer coverage on held-out. MiniLM and reciprocal rank fusion were weaker at 0.5611 and 0.7928 MRR@5. Repeated warm timings and both cached and uncached startup are recorded in `docs/benchmarks/`.
- Reduced graph partitioning and repeated AST and serialization work. Across three fresh-worker runs per path, GNM incremental RSS fell from 252.57 to 243.92 MiB at similar wall times. The historical slower-than-full incremental result did not recur on this host. Full GNM median increased from 9.9809 to 15.0034 s amid substantial sample and I/O variation. This provides no basis for an automatic full-rebuild policy. Seven JSON artifacts were byte-identical. A separate scoped Flask MiniLM run reused 22/25 vectors with maximum absolute difference `1.04e-7` versus a clean rebuild.
- Expanded impact checks from 13 expected caller relationships to 33 across ten cases. Verified 32 expected paths and zero extras. `requests.api.request` calling `Session.request` through a context manager remains conservatively unresolved.
- Verified 59 backend tests including live MySQL, the original lexical ranking benchmark, the production frontend build, Compose readiness, and four browser checks against the isolated authenticated Compose stack. Stopped the test stack and retained its data volumes. Benchmarks analyzed source only. No code was pushed.

## 2026-12-21 — v1.3.0 release preparation

- Confirmed that the default branch includes v1.2.0 and reviewed the Phase 9 diff and verification results. Captured the Jinja 3.1.6 named-template answer and an unsupported dependency abstention through the local frontend and API. The README records the test set, latency methodology, and evaluation limits.
- npm audit and a PyPI check of 59 installed backend and optional model package versions reported zero advisories. The release diff secret scan found no matches. Release checks are recorded in [GitHub Actions](https://github.com/Saranyanalluri/codebasebrain/actions).

## 2026-12-21 — Phase 9 evidence verification and abstention

- Added claim-level indexed source and direct graph evidence in the API and default CLI. Citation validation checks snapshot identity, document, file, symbol, exact range, and excerpt. Stale and fabricated citations are rejected when saving. The frontend shows supported claims and per-part abstention reasons. Existing provider mode remains available with a separate unverified-prose label.
- Diagnosed the Jinja gap as a tie between a single-name lookup and a multi-name loader. A documented lookup-by-name contract now disambiguates these cases. The original lexical benchmark passed 9/9 answer checks in both index formats, with Recall@5 still 9/9 and MRR@5 still 0.889 legacy and 0.833 module-aware.
- On 24 manually reviewed Flask, Requests, Jinja, and GNM questions, the verifier emitted 16/16 supported claims and 24/24 valid citations, accepted 0/20 unsupported parts, and correctly abstained on 16/16 wholly unsupported questions. It covered 8/8 answerable parts and classified 24/24 response statuses correctly. Retrieval plus verification took a median 2.75 ms and p95 31.13 ms on loaded indexes in this run.
- Verified 58 backend tests including live MySQL, four Playwright tests, the production frontend build, and the live Flask API smoke test. Regression cases include exact excerpts beyond the citation preview, wrong files or symbols, stale versions with reused IDs, false graph premises, partial answers, and named lookup. No database migration or dependency was added.

## 2026-12-21 — v1.2.0 release preparation

- Confirmed the default branch includes the published v1.1.0 commit and incremental indexing. Reviewed the impact analysis changes and reused the verified Phase 8 tests and benchmark below. Captured the modified-symbol caller paths and deleted-symbol historical evidence through the real local browser and API.
- npm audit and the PyPI advisory check for 59 installed backend and optional model package versions reported zero findings. The release diff secret scan found no matches. Release CI runs are recorded in [GitHub Actions](https://github.com/Saranyanalluri/codebasebrain/actions).

## 2026-12-21 — Phase 8 code change impact analysis

- Reused the module graph and the incremental publish workflow. Added per-file fingerprints, endpoint/test indicators, and capped unresolved-site evidence. The latest comparison retains the prior dependency metadata needed for deleted or changed definitions. A v1.1.0 index can still answer caller queries before richer impact metadata is built.
- Added authenticated repository impact endpoints and a browser view for changing dependency scope, depth, and result limits. Results distinguish static paths, inferred containment and entry-point roles, and historical edges. Git diff changed paths and rename hints are combined with AST fingerprints. Formatting-only changes can leave definitions unchanged. Runtime registration and arbitrary revision ranges are outside the supported view.
- Tested recursion, circular imports and calls, aliases, inheritance, cross-module paths, dynamic calls, and symbol additions, modifications, renames, and deletions. All 52 backend tests passed, including six on the restored isolated MySQL listener. Four Playwright tests, the production build, Python compilation, and `git diff --check` passed.
- The controlled, source-only benchmarks matched 2/2 Flask, 7/7 Requests, and 4/4 GNM reviewed caller relationships with zero extra results. Cold analysis took 154.67 ms, 62.13 ms, and 278.22 ms respectively. Warm medians were 0.048 ms, 0.060 ms, and 0.113 ms. Peak RSS was 52.1 MiB, 52.6 MiB, and 110.4 MiB. These results cover callers in the three reviewed scenarios.

## 2026-12-21 — v1.1.0 release preparation

- Scoped the performance results to the measured runs. With MiniLM, Flask went from 109.59 s to 43.35 s (60.44% less wall time) and reused 404 of 407 embeddings (99.26%). GNM reused 4,258 of 4,261 embeddings (99.93%). GNM lexical indexing went from 20.15 s to 28.13 s (39.60% longer). The interrupted GNM MiniLM rebuild provides equivalence evidence, with its wall time excluded from speedup estimates.
- Both repositories produced byte-for-byte identical JSON index artifacts and identical lexical rankings against the clean rebuilds. Reused the 46 backend, four browser, production build, and Compose verification results below. The tagged build is checked by [GitHub Actions](https://github.com/Saranyanalluri/codebasebrain/actions).
- The release secret scan found no matches in changed files. The npm lockfile audit and PyPI advisory check for all 28 packages in the deployed API reported zero findings.

## 2026-12-20 — Phase 7 incremental indexing

- Added a versioned SHA-256 source manifest and public GitHub commit/rename metadata. Change detection drives document reuse and conservative invalidation of affected import components, including new imports, re-exports, duplicated module names, and descendant overrides. Exact reordered MiniLM inputs reuse cached vectors. Files and symbols removed from the snapshot disappear from the active index; saved answers preserve historical evidence.
- Kept the staging directory and atomic catalog switch. Tests exercise concurrent starts, cancellation after staging, catalog failure after moving a candidate, old citation rejection, last-file deletion, Git rename detection, and equivalence to clean rebuilds. Successful job statistics are persisted by both catalogs. Alembic revision `0003_indexing_job_stats` upgrades the existing MySQL schema. Legacy indexes bootstrap through a full build.
- The authenticated Compose browser workflow exercises update statistics, full rebuild, and clearing a prior query while retaining its saved answer. The isolated Compose API indexed public GNM at `90ba15b`, then checked a new snapshot of the same commit. The first job took 42.10 s. The update took 20.13 s, reused all 4,258 documents and all graph files, and returned current citations and the same 11,765 edges. These live durations include fetching and snapshotting.
- The existing Flask, Click, and Jinja lexical benchmark stayed at Recall@5 9/9, answer checks 8/9, and module-aware MRR@5 0.833. The existing ranking and Jinja limitations remain open.
- The final backend suite passed all 46 tests with live MySQL. The production frontend build and all four Compose browser checks passed. Python compilation and `git diff --check` passed. The controlled Flask and GNM benchmarks matched the five index artifacts byte-for-byte and all four lexical top-five rankings per repository. Flask MiniLM reused 404 of 407 vectors and matched the clean rebuild within `5.96e-8`. Full-root GNM MiniLM reused 4,258 of 4,261 vectors in 41.37 s at 737.3 MiB peak RSS and matched the clean rebuild within `7.45e-8`. The GNM clean MiniLM rebuild took 2,291.50 s elapsed across a tool-host interruption. That time is recorded without using it to estimate speedup. The uninterrupted initial build took 602.97 s.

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
