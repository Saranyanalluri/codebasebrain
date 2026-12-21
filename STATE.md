# Project state

## v1.5.0 — Development complete, maintenance mode

All 11 development phases are complete. Maintenance covers correctness fixes, security and dependency updates, and documentation. Phase 11 was developed on `feature/product-polish` from v1.4.0 (`112161d`). The workspace now guards repository, index, and symbol requests against stale responses. It has keyboard-operable navigation, labeled forms, clearer loading and empty states, confirmation and error feedback for deletion, source line numbers, graph and symbol pagination, and mobile layouts. Git ingestion excludes application and MySQL configuration from Git child processes. Retrieval and benchmark artifacts are unchanged.

Fresh-checkout Compose verification used new loopback ports, credentials, and volumes. MySQL, API, and frontend reached healthy status. The deployment and browser checks used the working-tree changes on top of a clean v1.4.0 clone. The live MySQL regression suite used a separate test schema. The main deployment and its data were preserved.

### Final v1.5.0 release checklist

- [x] Run 60 backend tests including six live MySQL tests, build the frontend, and pass five Playwright tests against Compose.
- [x] Verify the baseline retrieval benchmark, review dependency and secret checks, and document setup, screenshots, and known limitations.
- [x] Review repository provenance and add the contributors' MIT license. Preserve the bundled Flask notice.
- [x] Obtain publication approval, review the final changes, and verify the release baseline.
- Release and hosted checks are recorded on [v1.5.0](https://github.com/Saranyanalluri/codebasebrain/releases/tag/v1.5.0), [main CI](https://github.com/Saranyanalluri/codebasebrain/actions/workflows/tests.yml?query=branch%3Amain), and [tag CI](https://github.com/Saranyanalluri/codebasebrain/actions/workflows/tests.yml?query=branch%3Av1.5.0).

## v1.4.0 — Phase 10 benchmarking and performance optimization

`feature/performance-optimization` starts at `v1.3.0` (`ef3e2a1`). The [release-tag CI](https://github.com/Saranyanalluri/codebasebrain/actions/runs/50741331838) passed before Phase 10 began. The lexical reranker restores the original three-repository MRR@5 from 0.833 to 0.889 with 9/9 Recall@5 and answer checks. The 60-question held-out set tied the symbol-aware baseline at 1.0000 MRR@5 and 30/30 Recall@5 with identical evidence scores. The broader benchmark covers 100 source-reviewed questions in five repositories. Expanded impact matched 32/33 expected callers with zero extras.

Flask and GNM full and incremental runs matched all seven JSON artifacts byte for byte across engines. GNM incremental median wall time and peak RSS went from 6.7143 s and 252.57 MiB to 6.6249 s and 243.92 MiB. GNM full median was slower in this sample. Flask incremental time was essentially flat. A scoped Flask MiniLM experiment reused 22/25 embeddings. See the [benchmark results and limitations](README.md#phase-10-performance-evaluation).

All 59 backend tests passed, including live MySQL. The production frontend build passed. An isolated Compose project reached healthy MySQL, API, and frontend status, and all four Playwright checks passed against it. The test project was stopped with its volumes retained. No dependency or schema changes. The release recheck reproduced the Flask hybrid MRR gap (0.6667 bundled vs. 0.6500 rebuilt, with 5/5 Recall@5 each). The 100-question set has source-reviewed labels and awaits independent reviewer sign-off. See [v1.4.0 release notes](https://github.com/Saranyanalluri/codebasebrain/releases/tag/v1.4.0) and [hosted CI](https://github.com/Saranyanalluri/codebasebrain/actions/workflows/tests.yml?query=branch%3Av1.4.0).

## v1.3.0 release — Phase 9 evidence verification and abstention

Implemented and verified locally on `feature/evidence-verification`. The API and default CLI derive structured claims from indexed Python statements and direct static graph edges. Each source citation is checked against its snapshot, file, symbol, range, and excerpt. The UI shows supported claims, their evidence, and explanations for partial answers and abstentions. The citation-check endpoint reports stale and fabricated references, and saving a citation requires the current snapshot. Existing saved answers remain historical. No database migration or LLM is required.

All 58 backend tests, including live MySQL, and all four Playwright tests passed. The production frontend build, live API smoke test, Python compilation, and `git diff --check` passed. The 24-question Flask, Requests, Jinja, and GNM evaluation found 16/16 supported claims, 24/24 valid citations, 0/20 false acceptances, 16/16 correct abstentions, and 8/8 answerable parts covered, with 2.75 ms median and 31.13 ms p95. The named-template fix raised the original Flask/Click/Jinja answer check to 9/9 in both index formats. Retrieval ranks were unchanged. See the [verification methodology, limits, and browser captures](README.md#evidence-verification-and-abstention). Hosted verification is recorded in [GitHub Actions](https://github.com/Saranyanalluri/codebasebrain/actions).

## v1.2.0 release — Phase 8 code change impact analysis

Implemented and verified locally on `feature/code-change-impact`. **Impact Analysis** can inspect a current symbol or the latest indexed change. It reports cycle-safe direct and transitive caller paths, reverse imports and inheritance, inferred containment and potential endpoint/test labels, and unresolved references. Historical graph evidence remains available for deleted or changed symbols. Index updates combine Git changed paths and rename hints with definition comparison, with snapshot fallback. The first index with impact evidence establishes the baseline. No database migration or model service is required.

All 52 backend tests, including six live MySQL tests, and four Playwright tests passed. The frontend production build, Python compilation, and `git diff --check` passed. The controlled Flask, Requests, and GNM benchmarks matched all 13 reviewed caller relationships. These three cases had 100% measured precision and recall. The [README](README.md#code-change-impact-analysis) records latency, peak memory, coverage limits, and links to authentic frontend captures. Hosted verification is recorded in [GitHub Actions](https://github.com/Saranyanalluri/codebasebrain/actions).

## v1.1.0 release — Phase 7 incremental indexing

Implemented on `feature/incremental-indexing`. The API, CLI, and frontend support incremental updates and an explicit full rebuild. Indexes contain versioned content hashes, and GitHub jobs record their source revision and use Git rename metadata when available. Unchanged documents and exact MiniLM inputs are reused. Conservative graph invalidation follows connected imports, additions, deletions, and inheritance, and removes stale symbols and edges. The existing active index stays queryable on cancellation or publication failure. MySQL revision `0003_indexing_job_stats` persists job statistics.

Phase 7 is verified. All 46 backend tests, including live MySQL, and all four Playwright tests passed. The frontend production build and Compose readiness passed. Public GNM re-indexed the same Git revision with all 4,258 documents reused and zero graph files rebuilt. Flask and GNM produced identical lexical indexes and rankings against clean rebuilds. MiniLM reused 404 of 407 Flask vectors and 4,258 of 4,261 GNM vectors, with maximum absolute differences of `5.96e-8` and `7.45e-8` versus the clean rebuilds. The tool host interrupted the GNM clean MiniLM timing. That rebuild completed and verified parity. See the [benchmark results](README.md#incremental-indexing-benchmark).

The measured Flask MiniLM update took 60.44% less wall time. The measured GNM lexical update took 39.60% longer. Hosted checks are recorded in [GitHub Actions](https://github.com/Saranyanalluri/codebasebrain/actions).

## v1.0.1 release verification — 2026-12-20

The deployed frontend clears the subdirectory when the GitHub URL changes, even before a registration is submitted. Production Docker images were verified through the browser with GNM (4,258 documents and 11,765 edges in 32.84 s) and Requests (707 documents and 1,025 edges in 4.24 s). FastAPI hit the default per-file cap and completed the full root at 512 KiB per file (6,042 documents and 6,042 edges in 24.12 s). PyTorch stopped at a deliberately configured 16 MiB staging limit in 14.85 s with the API still ready. The README records container memory and the actual GNM screenshot.

All 36 backend tests and four browser tests passed. The container build passed. The Git secret scan found no matches, and both npm and PyPI reported zero active advisories within the checked scope. The v1.0.1 release record and hosted workflow runs are available from the [repository releases](https://github.com/Saranyanalluri/codebasebrain/releases) and [GitHub Actions](https://github.com/Saranyanalluri/codebasebrain/actions) pages.

## GNM GitHub ingestion fix — 2026-12-20

The GitHub registration form now defaults to the repository root. The released form sent `src/flask` after the URL was changed to `https://github.com/google/GNM`, so the archive filter excluded every Python file. Existing registrations with that path can be re-registered with the subdirectory field blank.

The rebuilt Docker API indexed GNM from source alone. It accepted all 309 Python files and produced 4,258 documents and 11,765 graph edges. Cited answers, source lookup, symbol search, and call edges were verified in both `gnm/prediction` and `gnm/shape`. All 36 backend tests, including live MySQL, and four browser tests passed. The Flask, Click, and Jinja lexical benchmark held at 9/9 Recall@5 and 8/9 answer checks.

## v1.0.0 release verification — 2026-12-20

All 35 backend tests passed, including six live MySQL tests. The frontend production build and all three authenticated Compose browser checks passed. The full Compose restart preserved ownership, repository metadata, the active index, query history, saved citations, and graph evidence. MySQL, FastAPI, and Nginx returned healthy after startup.

The secret review covered the working tree, staged files, and 88 blobs reachable in pre-release history. It found no matches for the checked token/key signatures or local credential values. The npm audit found zero advisories. The rebuilt API and selected optional model packages had zero active PyPI advisories across 32 checked versions.

The module-aware ranking regression and the Jinja named-template answer miss remain documented. The GitHub Actions workflow provides the hosted release check.

## Latest handoff — Phase 6 verified locally

All planned phases are complete. The authenticated frontend now signs in, registers accounts, sends bearer credentials to all repository operations, and clears the page session on sign-out or expiry. Vite and Nginx preserve the browser host for the API origin check. Citation inspection rejects a changed index.

Verified on 2026-12-20 with 35 passing backend tests, including six on local MySQL 8.0.45, a production frontend build, and three Playwright tests passing on both Vite with an isolated API and the local Docker Compose deployment. All three Compose services reached healthy status. The hosted GitHub Actions run is pending a push. Phase 1's ranking and Jinja answer limitations remain open.

## Phase 3–6 status

- **Phase 3 (MySQL application metadata):** Complete and verified against an isolated local MySQL 8.0.45 instance (`127.0.0.1:3307`). Normalized SQLAlchemy 2.0 ORM schema (`users`, `repositories`, `indexing_jobs`, `query_history`, `saved_answers`, `saved_answer_citations`), PyMySQL connection pooling, Alembic migrations (`0001_initial_schema`, `0002_user_auth_columns`), and idempotent JSON-to-MySQL migration (`app/api/db/migrate_json.py`) are verified. `JsonCatalog` remains available as the default when no MySQL URL is configured, and retrieval indexes remain file-based.
- **Phase 4 (Frontend):** Implemented in `frontend/` with React 19, TypeScript, Vite, and Tailwind CSS v4 (`tsc -b && vite build` passed).
- **Phase 5 (Authentication & security):** Implemented optional PBKDF2-HMAC-SHA256 + signed HMAC-SHA256 bearer auth (`CODEBASEBRAIN_AUTH_ENABLED=true`), per-user repository ownership enforcement, and security response headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`).
- **Phase 6 (Deployment & CI/CD):** Added `Dockerfile`, `frontend/Dockerfile`, `frontend/nginx.conf`, `docker-compose.yml`, and updated `.github/workflows/tests.yml` with MySQL 8.0 service tests and frontend build checks.

All 35 backend tests (including 6 live MySQL integration tests and 2 auth/ownership tests), `tests.live_api_smoke`, and `frontend` production build pass.

## Phase 2 status

The local FastAPI service is implemented and verified. It exposes repository management, local and public GitHub ingestion, indexing jobs, cited queries, symbol search, graph inspection, and health and readiness. Swagger UI and OpenAPI describe the versioned endpoints. The CLI and its bundled indexes remain available.

The service uses API-managed snapshots and a single-process JSON catalog behind a persistence interface. Jobs publish new indexes atomically and retain the prior published index when a rebuild fails or is cancelled. The API uses lexical retrieval and deterministic answers locally. Authentication and user ownership are part of Phase 5.

Both loopback workflows, one for the local Flask checkout and one for a fresh public GitHub clone, completed registration, indexing, query, citation lookup, graph inspection, and deletion. Each indexed 404 documents and 656 graph edges. Job state and catalog persistence, concurrent requests, input limits, and failure paths are exercised by the API tests.

## Phase 1 status

The Python CLI and module-aware indexer are implemented and verified locally. The bundled Flask index and older graph format remain usable. Rebuilding into a fresh directory produces a version 2 graph with module-aware symbol and dependency edges. JSON and NumPy remain the retrieval storage.

The resolver handles local definitions, common import aliases and re-exports, cross-file inheritance, and calls supported by static binding evidence. Unknown receivers, competing overrides, and shadowed bindings can leave calls unresolved. Legacy indexes retain their name-only graph semantics until rebuilt.

## Verification

| Check | Baseline | Module-aware |
| --- | --- | --- |
| Offline regression tests | 8 passing before Phase 1 | 12 passing |
| Flask hybrid Recall@5 | 5/5 bundled | 5/5 rebuilt |
| Flask hybrid MRR@5 | 0.667 bundled | 0.650 rebuilt |
| Three-repository lexical Recall@5 | 9/9 legacy | 9/9 |
| Three-repository lexical MRR@5 | 0.889 legacy | 0.833 |
| Citation-and-fact answer checks | 8/9 legacy | 8/9 |

The rebuilt Flask index contains 404 code documents and 656 graph edges. The Phase 1 ranking regression remains a known limitation. Lower MRR means some expected symbols moved down within the top five. The Jinja named-template case still selects a neighboring implementation as the primary answer in both versions. The measurements apply to the listed snapshots and questions.

## Remaining phases

| Phase | Status |
| --- | --- |
| 2. FastAPI | Complete and verified locally |
| 3. MySQL application metadata | Complete and verified against isolated local MySQL 8.0.45 |
| 4. React, TypeScript, and Tailwind frontend | Complete and verified (`tsc -b && vite build`) |
| 5. Authentication and ingestion security | Complete and verified (PBKDF2 + HMAC-SHA256 bearer auth & ownership) |
| 6. Deployment and full-stack testing | Complete (`Dockerfile`, `docker-compose.yml`, CI workflow, 35/35 tests) |

Local development uses the offline answer generator and optional local MiniLM retrieval. The original passing tests and benchmark remain available. See [DEVELOPMENT_LOG.md](DEVELOPMENT_LOG.md) for commands and acceptance checks.
