# CodebaseBrain

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

CodebaseBrain helps developers understand an unfamiliar Python repository. It indexes definitions, imports, and statically resolved calls so you can ask how a feature works, inspect its dependencies, and check an answer against cited source lines. The bundled Flask index works immediately from the CLI.

[Docker quick start](#docker-compose) · [Architecture and storage](#architecture-and-storage) · [API documentation](#run-the-api) · [Benchmarks](#phase-10-performance-evaluation) · [Troubleshooting](#troubleshooting)

## Features

- Register local Python directories or ingest public GitHub repositories. Track, cancel, and retry indexing jobs.
- Update indexes incrementally and inspect file changes, reused documents and embeddings, and elapsed time.
- Trace code change impact through static dependency paths and identify potentially affected endpoints and tests.
- Verify answers claim by claim against indexed Python source or static graph edges. The app shows supported parts and explains when evidence is insufficient.
- Ask questions with source citations, search symbols, and inspect call and import relationships.
- View query history and save answers with their citations.
- Use optional account registration and repository ownership. Run the API with local deterministic answers or enable local MiniLM retrieval in the CLI.

## Technology stack

| Layer | Technology |
| --- | --- |
| Frontend | React 19, TypeScript, Vite, Tailwind CSS 4 |
| Backend | Python 3.12, FastAPI, Uvicorn, Pydantic |
| Retrieval | Python AST and symbol tables, BM25, optional MiniLM embeddings |
| Storage | MySQL 8.0, SQLAlchemy, Alembic, optional JSON catalog, JSON and NumPy retrieval indexes |
| Delivery | Docker Compose, Nginx, GitHub Actions, Playwright |

## Screenshots

These workspace views were captured from the isolated Compose deployment using the real browser test fixture.

![Indexing job dashboard showing the completed stage, source changes, and cache statistics](docs/screenshots/indexing-dashboard.png)

![A CodebaseBrain answer with a primary citation and matching Python source](docs/screenshots/cited-answer.png)

![CodebaseBrain showing the source excerpt and static call edge for the selected symbol](docs/screenshots/dependency-graph.png)

![Impact analysis showing the source location and path of a direct static caller](docs/screenshots/workspace-impact.png)

![An unsupported question with an evidence abstention and its reason](docs/screenshots/workspace-abstention.png)

The following captures show public GNM and a source-change example from earlier deployments.

![The deployed CodebaseBrain frontend showing a cited answer from the GNM shape package](docs/screenshots/gnm-cited-answer.png)

The following Impact Analysis captures use a synthetic quote service indexed through the local frontend and API.

![Impact Analysis showing caller paths from a modified pricing function to a potential HTTP endpoint and test](docs/screenshots/impact-dependency-paths.png)

![Impact Analysis showing a deleted pricing symbol and its direct caller in the previous snapshot](docs/screenshots/impact-deleted-symbol.png)

## Run locally

Use Python 3.12 and run commands from the project root. On Windows, activate an existing virtual environment with `.\.venv\Scripts\Activate.ps1` or run `.\.venv\Scripts\python.exe` in place of `python`.

```sh
python -m pip install -r requirements.txt
python -m app.main --lexical --query "How does Flask dispatch an incoming HTTP request?"
```

`--lexical` uses BM25 and the code graph without downloading a model. To enable the default hybrid search, install the semantic dependencies and omit `--lexical`. The first semantic run downloads MiniLM unless the model is already cached. Set `HF_HUB_OFFLINE=1` to use an existing model cache without network requests.

```sh
python -m pip install -r requirements-semantic.txt
python -m app.main --query "How does Flask register URL rules?"
```

Omit `--query` for an interactive prompt. The default CLI uses the same local evidence verification as the API. An optional positional provider name enables model-generated prose with a separate provider-mode label.

| Provider | Setup |
| --- | --- |
| `mock` | No extra setup. Verifies that the CLI can invoke a provider. |
| `local` | Install `requests`. Run a llama.cpp server with a model loaded at `127.0.0.1:8080`. The adapter calls `POST /completion`. |
| `claude` | Install `anthropic` and set `ANTHROPIC_API_KEY`. |
| `openai` | Install `openai` and set `OPENAI_API_KEY`. |

```sh
python -m app.main mock --lexical --query "How does Flask dispatch a request?"
```

Cloud providers receive the question and retrieved source excerpts. Enable them only for source you are authorized to share. If a configured provider fails or returns an empty answer, the CLI reports the failure and uses local evidence.

## Index a Python source directory

Specify a source directory and a new output directory. For packages under a `src` layout, pass the package directory.

```sh
python -m app.index_repository data/repositories/flask/src/flask data/indexes-flask-rebuilt
python -m app.main --lexical --index-dir data/indexes-flask-rebuilt --query "How does Flask register URL rules?"
```

The first command requires the Flask source checkout at the example path. Indexing parses Python without importing or executing the target modules. It discovers definitions, records package and import bindings, resolves supported inheritance and call relationships, and extracts source documents. It publishes the JSON artifacts together in a new directory. Choose a fresh output path for each rebuild.

After editing the checkout, pass the previous index to reuse its cache. Use `--full` to rebuild from the same source without reuse. Add `--embeddings` to both builds to generate and reuse MiniLM vectors with an already cached local model and `requirements-semantic.txt` installed.

```sh
python -m app.index_repository data/repositories/flask/src/flask data/indexes-flask-updated --previous-index data/indexes-flask-rebuilt
```

## Architecture and storage

```mermaid
flowchart LR
    Browser["React frontend"] --> Proxy["Nginx or Vite proxy"]
    Proxy --> API["FastAPI /api/v1"]
    API --> Catalog["MySQL or JSON catalog"]
    API --> Worker["Indexing worker"]
    Source["Local source or public GitHub"] --> Worker
    Worker --> Graph["Module-aware AST and graph indexing"]
    Graph --> Files["File-based index snapshots"]
    API --> Engine["Retrieval and local answers"]
    CLI["Python CLI"] --> Engine
    Files --> Engine
```

1. New indexes write schema-version 2 graphs with module nodes and file-and-line symbol IDs. The documents retain their numeric IDs and short names and include module-qualified names such as `flask.app.Flask.dispatch_request`. Graph edges reference symbol or module IDs. The bundled legacy index remains readable. The legacy `resolved_calls.json` export includes calls whose short names identify both ends uniquely. Use `code_graph.json` for the full module-aware graph.
2. The retriever ranks candidates with BM25 and, in hybrid mode, MiniLM. It expands from those candidates through the graph and fuses the ranks with identifier and name scores.
3. The context builder joins results to their indexed documents, follows graph relationships, and parses source snippets into structured control flow. The CLI formats that evidence locally or passes it to the selected provider.
4. Incremental indexing hashes all files in the source snapshot. It reuses documents for unchanged paths and rebuilds graph edges within import components touched by a change. This includes dependents of newly resolved imports and bases whose descendants changed. An index with a compatible manifest provides the cache. Optional MiniLM indexing reuses vectors by exact model input, even when document IDs shift. The tracked legacy `semantic_embeddings.npy` remains with the original artifacts. Current indexes store vectors in `code_documents.embeddings.npz`.

The Python CLI and local FastAPI service share this engine. Flask is a sample corpus. The API stores application metadata in a JSON catalog by default or in MySQL when configured. Retrieval indexes remain file-based with either backend. The CLI retains its optional local MiniLM integration. The API uses BM25, the graph, and the deterministic answer generator by default.

### MySQL schema

```mermaid
erDiagram
    USERS o|--o{ REPOSITORIES : owns
    USERS o|--o{ QUERY_HISTORY : runs
    USERS o|--o{ SAVED_ANSWERS : saves
    REPOSITORIES ||--o{ INDEXING_JOBS : queues
    REPOSITORIES ||--o{ QUERY_HISTORY : records
    REPOSITORIES ||--o{ SAVED_ANSWERS : keeps
    INDEXING_JOBS o|--o{ QUERY_HISTORY : identifies_snapshot
    INDEXING_JOBS o|--o{ SAVED_ANSWERS : identifies_snapshot
    QUERY_HISTORY o|--o{ SAVED_ANSWERS : supplies
    SAVED_ANSWERS ||--o{ SAVED_ANSWER_CITATIONS : contains
```

Repositories also point to their last job and active index job. Deleting a repository removes its jobs, query history, and saved answers. Saved-answer citations follow their parent answer. Optional references use nullable foreign keys. See the [ORM models](app/api/db/models.py) and [Alembic migrations](alembic/versions/).

### Repository structure

| Path | Purpose |
| --- | --- |
| [`app/`](app/) | CLI, Python source indexing, retrieval, and answer generation |
| [`app/api/`](app/api/) | REST routes, indexing jobs, ingestion, and catalog adapters |
| [`frontend/`](frontend/) | Browser application and Playwright tests |
| [`alembic/`](alembic/) | MySQL migrations |
| [`data/indexes/`](data/indexes/) | Bundled Flask index fixtures and [upstream license notice](data/indexes/FLASK-LICENSE.txt) |
| [`tests/`](tests/) | Backend, MySQL, smoke, and benchmark tests |

## Run the API

From the project root, install the API requirements and bind to loopback.

```powershell
python -m pip install -r requirements-api.txt
python -m uvicorn app.api.main:app --host 127.0.0.1 --port 8000
```

Swagger UI is at `http://127.0.0.1:8000/docs`. The OpenAPI schema is at `/openapi.json`. Use `GET /health` for liveness and `GET /ready` for catalog startup readiness. Use one API process per data directory. Authentication and repository ownership checks are available through the optional configuration below.

The REST prefix is `/api/v1`. The example uses a Flask checkout under the default local source root.

```powershell
$base = 'http://127.0.0.1:8000/api/v1'
$registration = @{
    name = 'Flask'
    source = @{ kind = 'local'; path = 'flask/src/flask' }
} | ConvertTo-Json
$repo = Invoke-RestMethod -Method Post -Uri "$base/repositories" -ContentType 'application/json' -Body $registration
$repoUrl = "$base/repositories/$($repo.id)"
$job = Invoke-RestMethod -Method Post -Uri "$repoUrl/jobs"
do {
    Start-Sleep -Milliseconds 250
    $job = Invoke-RestMethod -Uri "$base/jobs/$($job.id)"
} while ($job.status -in 'queued', 'running', 'cancelling')
if ($job.status -ne 'succeeded') { throw ($job | ConvertTo-Json -Depth 5) }
$query = @{ question = 'How does Flask dispatch an incoming HTTP request?'; top_k = 5 } | ConvertTo-Json
$answer = Invoke-RestMethod -Method Post -Uri "$repoUrl/query" -ContentType 'application/json' -Body $query
$citation = $answer.citations[0]
$symbolId = [Uri]::EscapeDataString($citation.symbol_id)
Invoke-RestMethod -Uri "$repoUrl/graph?symbol_id=$symbolId"
```

For GitHub ingestion, use `source = @{ kind = 'github'; url = 'https://github.com/pallets/flask'; subdirectory = 'src/flask' }`. This path requires a local Git installation and HTTPS access to GitHub. The service uses a shallow clone and stages regular Python files from its archived HEAD. Local paths are relative to the configured source root. Symlinks and junctions are skipped in the staged snapshot. Neither ingestion method runs repository code.

| Endpoint under `/api/v1` | Result |
| --- | --- |
| `POST /repositories` | Register a source and return `201` |
| `GET /repositories`, `GET /repositories/{id}` | List or inspect registrations |
| `DELETE /repositories/{id}` | Remove API-managed metadata and index, returning `204` |
| `POST /repositories/{id}/jobs` | Start indexing and return `202` with a job location. Optional body `{"mode":"full"}` forces a rebuild. An omitted body or `{"mode":"incremental"}` uses a compatible baseline when available. |
| `GET /repositories/{id}/jobs`, `GET /jobs/{id}` | List jobs or inspect progress, status, failure details, and successful job statistics |
| `POST /jobs/{id}/cancel` | Request cancellation and return `202` |
| `POST /repositories/{id}/query` | Get claim-level source or graph evidence, an answer status, and explanations for unsupported parts (records query history) |
| `POST /repositories/{id}/citations/verify` | Check citation documents, files, symbols, line ranges, and excerpts against an `index_job_id` |
| `GET /repositories/{id}/queries`, `GET /queries/{query_id}`, `DELETE /queries/{query_id}` | List, inspect, or delete persisted query history |
| `POST /repositories/{id}/saved-answers` | Save an answer with normalized citation metadata and return `201` |
| `GET /repositories/{id}/saved-answers`, `GET /saved-answers/{answer_id}`, `DELETE /saved-answers/{answer_id}` | List, inspect, or delete saved answers |
| `GET /repositories/{id}/symbols?q=...` | Search indexed names and source paths |
| `GET /repositories/{id}/symbols/{document_id}/source` | Get the indexed excerpt and its source lines |
| `GET /repositories/{id}/graph?symbol_id=...` | Inspect graph edges and their endpoint nodes |
| `GET /repositories/{id}/impact/changes` | List added, modified, renamed, and deleted symbols in the latest index comparison |
| `GET /repositories/{id}/impact` | Analyze reverse dependencies for exactly one `symbol_id` or `change_id` |

List and graph routes accept `offset` and `limit`. Requests that fail return an `error` object containing `code`, `message`, and validation `details`. Failed indexing jobs keep their error details in the job record. A failed or cancelled rebuild leaves the last published index queryable. Pass the query's `index_job_id` to the source route to detect stale citations. The `primary_citation_document_id` identifies the first cited source. Ranked retrieval results are candidates. Supported claims carry their own evidence.

Use **Update index** on an indexed repository and **Full rebuild** in its **Jobs** tab. GitHub jobs record the cloned commit and consult Git rename detection for added/deleted paths when the previous commit is available. Local directories use exact content matches for unambiguous renames. A rename with edited content may appear as an addition and deletion when Git cannot identify it. Both paths produce the same active index. The standard deployment uses lexical retrieval. For optional offline embedding generation on a host-run API, install the semantic requirements, cache the pinned MiniLM model, and set `CODEBASEBRAIN_INDEX_EMBEDDINGS=true`. Allow more indexing time with `CODEBASEBRAIN_JOB_TIMEOUT` for large local models or sources.

### API configuration

| Environment variable | Default |
| --- | --- |
| `CODEBASEBRAIN_DATA_DIR` | `data/api` |
| `CODEBASEBRAIN_LOCAL_ROOT` | `data/repositories` |
| `CODEBASEBRAIN_STORAGE_BACKEND` | `auto` (`mysql` when MySQL settings are provided, otherwise `json`) |
| `CODEBASEBRAIN_DATABASE_URL` | Unset. Example: `mysql+pymysql://user:password@127.0.0.1:3306/codebasebrain?charset=utf8mb4` |
| `CODEBASEBRAIN_DB_HOST`, `CODEBASEBRAIN_DB_PORT` | `127.0.0.1`, `3306` |
| `CODEBASEBRAIN_DB_NAME`, `CODEBASEBRAIN_DB_USER`, `CODEBASEBRAIN_DB_PASSWORD` | Unset (alternative to `CODEBASEBRAIN_DATABASE_URL`) |
| `CODEBASEBRAIN_DB_POOL_SIZE`, `CODEBASEBRAIN_DB_MAX_OVERFLOW` | `5`, `10` |
| `CODEBASEBRAIN_DB_POOL_RECYCLE`, `CODEBASEBRAIN_DB_POOL_TIMEOUT` | `1800`, `30` |
| `CODEBASEBRAIN_ALLOWED_HOSTS` | `127.0.0.1,localhost,::1` |
| `CODEBASEBRAIN_CORS_ORIGINS` | Empty. Set a comma-separated list of HTTP origins to allow browser access. |
| `CODEBASEBRAIN_LOG_LEVEL` | `INFO` |
| `CODEBASEBRAIN_GITHUB_ENABLED` | `true` |
| `CODEBASEBRAIN_WORKERS`, `CODEBASEBRAIN_MAX_PENDING_JOBS` | `2`, `8` |
| `CODEBASEBRAIN_MAX_REPOSITORIES` | `50` |
| `CODEBASEBRAIN_MAX_ENTRIES`, `CODEBASEBRAIN_MAX_FILES` | `15000` scanned entries, `2000` Python files |
| `CODEBASEBRAIN_MAX_FILE_BYTES`, `CODEBASEBRAIN_MAX_SOURCE_BYTES` | `262144`, `16777216` |
| `CODEBASEBRAIN_MAX_JOB_BYTES`, `CODEBASEBRAIN_JOB_TIMEOUT` | `134217728` monitored staging bytes, `180` seconds |
| `CODEBASEBRAIN_MAX_REQUEST_BYTES` | `16384` |

The allowed source root and API data directory must be separate. Local source is an operator-controlled directory. Job history is bounded, staging size is checked during work, and cancellation or timeout can stop the indexing subprocess. API deletion removes the registered copy and index; the original local checkout stays in place.

### MySQL setup and migrations

Retrieval indexes remain file-based under `CODEBASEBRAIN_DATA_DIR`. Application metadata (repositories, indexing jobs, query history, saved answers, citations, and users) can use MySQL Community Edition 8.0 via SQLAlchemy and Alembic:

```powershell
$env:CODEBASEBRAIN_DATABASE_URL = "mysql+pymysql://codebasebrain:<password>@127.0.0.1:3307/codebasebrain?charset=utf8mb4"
python -m alembic upgrade head
python -m app.api.db.migrate_json --json-path data/api/catalog.json --dry-run
python -m app.api.db.migrate_json --json-path data/api/catalog.json
```

### Authentication (optional)

Set `CODEBASEBRAIN_AUTH_ENABLED=true` and `CODEBASEBRAIN_AUTH_SECRET=<random-secret>` to require bearer authentication (`POST /api/v1/auth/register`, `POST /api/v1/auth/login`, `GET /api/v1/auth/me`) and enforce per-user repository ownership.

The browser displays sign-in and registration when authentication is enabled. The session stays in memory for the current page. Reloading the page or signing out requires a fresh sign-in.

### Frontend (React, TypeScript, Tailwind CSS)

```powershell
cd frontend
npm ci
npm run dev
```

Vite serves the UI on `http://127.0.0.1:5173` and proxies `/api`, `/health`, and `/ready` to `http://127.0.0.1:8000`.

### Docker Compose

Install Docker Desktop on Windows or macOS, or Docker Engine with the Compose plugin on Linux. From a terminal, clone the repository and enter its directory.

```sh
git clone https://github.com/Saranyanalluri/codebasebrain.git
cd codebasebrain
```

**Windows (PowerShell)**

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

**Linux or macOS**

```sh
test -f .env || (umask 077 && cp .env.example .env)
```

Fill the blank `MYSQL_PASSWORD`, `MYSQL_ROOT_PASSWORD`, and `CODEBASEBRAIN_AUTH_SECRET` entries with separate random values. Reuse existing MySQL credentials with an existing Compose volume. The [template](.env.example) enables sign-in. Keep the auth secret stable across restarts. With Docker running, start the stack.

```sh
docker compose config --quiet
docker compose up --build --wait
```

Open the [workspace](http://127.0.0.1:5173) or [FastAPI Swagger UI](http://127.0.0.1:8000/docs). Set `CODEBASEBRAIN_UI_PORT` or `CODEBASEBRAIN_API_PORT` if another service uses a default port. Set `CODEBASEBRAIN_REPOSITORIES_DIR` to change the read-only source mount. Run `docker compose stop` to stop the services while retaining database and index volumes.

1. Create an account, then select **Register**. Use a relative directory under the source mount or a public GitHub URL. For example, enter `https://github.com/pallets/flask` with `src/flask` as the optional subdirectory. Leaving it blank indexes the repository root. Changing the URL clears the previous subdirectory.
2. Select **Index** and follow the job in **Jobs**. Once it succeeds, ask “How does Flask dispatch an incoming HTTP request?” under **Ask & Citations**. Open **Inspect Graph** to see the source and edges, or **Save Answer** to retain the answer and citations in **History & Saved**.
3. Open **Symbols & Graph** to search by symbol or file path. After a source change, select **Update index** and open **Impact Analysis** to review changed symbols, caller paths, and unresolved references. A query with too little evidence shows **Evidence unavailable** and the reason.

For host development, use Python 3.12 and Node.js 22. Run `python3.12 -m venv .venv` and `source .venv/bin/activate` on Linux/macOS, or `py -3.12 -m venv .venv` and `.\.venv\Scripts\Activate.ps1` on Windows. Then follow [Run the API](#run-the-api) and [Frontend](#frontend-react-typescript-tailwind-css).

### Troubleshooting

| Symptom | What to check |
| --- | --- |
| Compose reports a missing setting | Copy [`.env.example`](.env.example) to `.env` and fill its three blank secrets. Use `docker compose config --quiet` to validate without displaying values. |
| MySQL is unhealthy | Check `docker compose ps` and `docker compose logs mysql`. Match the configured user and password to the existing volume. For an independent trial use a distinct Compose project name and unused loopback ports. |
| API or browser is unavailable | Check `docker compose ps` and `docker compose logs api frontend`. Open `/ready` on the configured API port. On the dashboard use **Retry connection** when the API is ready again. |
| Local path is rejected | Enter a relative directory within `CODEBASEBRAIN_REPOSITORIES_DIR` and check that the container can read it. Symlinks and paths outside the mount are rejected. |
| Indexing reports an empty source or a limit | Check the registered GitHub subdirectory and the indexing job details. Use a smaller source scope. If a specific Python file exceeds the Compose default, set `CODEBASEBRAIN_MAX_FILE_BYTES` in `.env` and run `docker compose up --wait`. |
| Sign-in is required after refreshing | Browser sessions use in-memory bearer tokens. Sign in again to recover access to your persisted repository catalog and saved answers. |

Use the Compose app on loopback with trusted users. Accounts isolate catalog records, while users of the same deployment can register readable directories from the shared source mount. Mount only source that those users may index. Keep `.env` local and the signing secret stable across restarts.

## Verification

v1.5.0 passed **60 backend tests** including six live MySQL tests, a production frontend build, and **five Playwright tests** against an isolated Compose deployment. The authenticated browser journey checks registration, sign-in, source indexing, cited Q&A, saved answers, symbol search, dependency graphs, impact analysis, index updates, and abstention. A separate test covers keyboard navigation and delayed responses at 320 px. See [release notes](https://github.com/Saranyanalluri/codebasebrain/releases/tag/v1.5.0).

The v1.3.0 local verification passed 58 backend tests, including live MySQL, the frontend production build, four Playwright tests, and the live API smoke test. See [the development log](DEVELOPMENT_LOG.md) and [hosted CI](https://github.com/Saranyanalluri/codebasebrain/actions) for verification.

| Benchmark | Legacy or bundled | Module-aware rebuild |
| --- | ---: | ---: |
| Flask hybrid Recall@5 | 5/5 | 5/5 |
| Flask hybrid mean reciprocal rank | 0.667 | 0.650 |
| Flask, Click, and Jinja lexical Recall@5 | 9/9 | 9/9 |
| Three-repository lexical mean reciprocal rank at 5 | 0.889 | 0.889 |
| Citation-and-fact answer checks after the Phase 9 named-lookup fix | 9/9 | 9/9 |

The original module-aware run scored 0.833 MRR@5. The lexical reranker restored the Flask request-dispatch result to first place. The reranker applies only to lexical retrieval. The legacy Flask hybrid gap (0.667 bundled versus 0.650 rebuilt on five questions) remains open. The reciprocal rank fusion experiment below is a separate benchmark configuration.

### Phase 10 performance evaluation

Local verification passed **59 backend tests**, including live MySQL, a frontend production build, and **four Playwright tests** against healthy MySQL, FastAPI, and Nginx Compose services.

The [100-question set](tests/phase10_cases.py) uses source-reviewed labels for Flask `d318b683`, Requests `76dfda3`, Jinja 3.1.6, FastAPI `48f3584`, and GNM `90ba15b`. Labels were defined independently of system predictions. Independent reviewer sign-off remains outstanding. The 40 development cases guided reranker selection. The 60 held-out cases were frozen before scoring. The scoped replay indexes the listed source files and their package initializers. Many answerable questions explicitly name symbols. The results describe these source scopes and questions.

Held-out retrieval used 20 candidates, fixed local settings, and three warm retrieval-plus-verification samples per question. Recall and MRR use the 30 labeled retrieval targets. The first-query timings and peak worker RSS are in the artifacts.

| Mode | Recall@5 | MRR@5 | Warm p50 / p95 |
| --- | ---: | ---: | ---: |
| BM25 | 30/30 | 0.9178 | 2.604 / 13.322 ms |
| Symbol-aware lexical | 30/30 | 1.0000 | 4.586 / 8.418 ms |
| Symbol-aware with lightweight reranking | 30/30 | 1.0000 | 4.594 / 8.397 ms |
| MiniLM | 22/30 | 0.5611 | 50.097 / 78.012 ms |
| BM25 + MiniLM reciprocal rank fusion | 29/30 | 0.7928 | 55.071 / 80.147 ms |

The reranker raised development MRR@5 from 0.9250 to 0.9500 with 20/20 Recall@5 and unchanged evidence scores. It tied the symbol-aware baseline on held-out cases. Across all five held-out modes, 39/39 emitted claims were supported, 68/68 citations were valid, all 30 unsupported questions correctly abstained with zero false acceptances, and 29/30 answerable questions were covered. The development symbol-aware runs had 26/31 supported claims and 17/20 covered answers. Broad Jinja render wording can still pick the wrong definition.

Fresh worker loads for cached MiniLM took 14.24–20.68 s at 508.16–514.63 MiB peak RSS and reused every embedding. Lexical loads in that replay took 33.15–104.53 ms at 42.79–48.48 MiB. [Uncached held-out results](docs/benchmarks/phase10-retrieval-heldout.json), [cached startup](docs/benchmarks/phase10-cached-startup.json), and [development results](docs/benchmarks/phase10-retrieval-development.json) include per-repository observations.

Controlled Flask and GNM indexing used three fresh workers per path and compared against v1.3.0 on the same edited snapshots. The table shows median wall time and peak worker RSS with embeddings disabled.

| Scope and path | v1.3.0 time / RSS | Phase 10 time / RSS |
| --- | ---: | ---: |
| Flask full | 0.8082 s / 33.12 MiB | 0.7381 s / 33.01 MiB |
| Flask incremental | 0.6648 s / 34.29 MiB | 0.6668 s / 34.35 MiB |
| GNM full | 9.9809 s / 220.39 MiB | 15.0034 s / 219.88 MiB |
| GNM incremental | 6.7143 s / 252.57 MiB | 6.6249 s / 243.92 MiB |

The earlier GNM lexical incremental slowdown did not recur. Separate profiles showed less work in graph construction and serialization, while full GNM wall time was slower and varied substantially between samples. These measurements did not justify switching automatically to full indexing. All seven JSON artifacts matched byte for byte across paths and versions. In a separate two-source-file Flask MiniLM experiment, incremental reused 22/25 embeddings, took 15.65 s versus 16.76 s full, and used 504.25 versus 668.67 MiB median peak RSS. The maximum vector difference was `1.04e-7`. See the [lexical profiles and samples](docs/benchmarks/phase10-indexing.json) and [MiniLM experiment](docs/benchmarks/phase10-embedding-reuse.json).

The [expanded impact check](docs/benchmarks/phase10-impact.json) matched 32 of 33 expected caller relationships across ten cases, with zero extra results (100% precision, 96.97% recall). The missed caller is `requests.api.request`. Its `with sessions.Session() as session` statement binds the return value of `Session.__enter__`, which returns `self` in the reviewed source. The analyzer leaves that receiver unresolved. A generic constructor-based shortcut would produce incorrect edges when `__enter__` returns a different object. Cold analysis ranged from 11.56 to 487.86 ms, warm p95 from 0.064 to 0.471 ms, and peak RSS from 52.3 to 111.0 MiB.

Use the source revisions above without executing the analyzed packages. Replace the sample paths with your local source directories. The optional `--semantic` and `--embeddings` flags use the pinned local MiniLM model and require a populated model cache. Use a fresh `--workspace` for an embedding-cache miss and repeat against the same workspace for a cached start.

```sh
git worktree add --detach .local/phase10-baseline v1.3.0
python -m tests.benchmark_retrieval_performance --flask data/repositories/flask/src/flask --requests .local/phase8-requests/src/requests --jinja .local/jinja/src/jinja2 --fastapi .local/phase10-fastapi/fastapi --gnm .local/phase7-gnm --split heldout --semantic --repeat 3 --output .local/heldout.json
python -m tests.benchmark_index_profile --flask data/repositories/flask/src/flask --gnm .local/phase7-gnm --baseline-engine .local/phase10-baseline --repeat 3 --profile --output .local/indexing.json
python -m tests.benchmark_index_profile --flask data/repositories/flask/src/flask --source-files __init__.py helpers.py --repeat 3 --embeddings --output .local/embedding-reuse.json
python -m tests.benchmark_impact --expanded --flask data/repositories/flask/src/flask --requests .local/phase8-requests/src/requests --jinja .local/jinja/src/jinja2 --fastapi .local/phase10-fastapi/fastapi --gnm .local/phase7-gnm --output .local/impact.json
```

Use `--split development` for the development replay. The committed development report uses lexical modes only.

### Public repository ingestion

Measured locally on 2026-12-20. Time is the indexing job's elapsed time. Memory includes the API container and its workers, including file cache. These measurements describe individual runs.

| Repository | Scope and outcome | Time | Documents | Graph edges | Peak container memory |
| --- | --- | ---: | ---: | ---: | ---: |
| [google/GNM](https://github.com/google/GNM) | Root, browser indexing, cited Q&A, and graph passed | 32.84 s | 4,258 | 11,765 | 394.5 MiB sampled |
| [psf/requests](https://github.com/psf/requests) | Root, browser indexing passed | 4.24 s | 707 | 1,025 | 265.6 MiB sampled |
| [fastapi/fastapi](https://github.com/fastapi/fastapi) | Root, indexing, symbol search, and citations passed with a 512 KiB per-file limit | 24.12 s | 6,042 | 6,042 | 373.3 MiB high-water mark |
| [pytorch/pytorch](https://github.com/pytorch/pytorch) | Stopped at a 16 MiB staging budget and the API stayed ready | 14.85 s | 0 | 0 | 116.8 MiB high-water mark |

At the default 256 KiB per-file limit, FastAPI returned `file_size_limit`. Restricting the scope to `fastapi/` still reached the same limit at `fastapi/routing.py`. No upstream packages were installed or executed.

```sh
python -m unittest discover -v
python -m tests.live_api_smoke
python -m tests.live_api_smoke --github https://github.com/pallets/flask --subdirectory src/flask
python -m tests.evaluate_retrieval
python -m app.index_repository data/repositories/flask/src/flask .local/flask-hybrid-rebuild
python -m tests.evaluate_retrieval --index-dir .local/flask-hybrid-rebuild
python -m tests.benchmark_engine
```

To also run the live MySQL integration tests in `tests/test_mysql_integration.py`, set `CODEBASEBRAIN_TEST_MYSQL_URL` to a dedicated test database before running `python -m unittest discover -v`.

To run browser checks from `frontend`, install the API dependencies for the Python interpreter on your path and run:

```sh
npm ci
npx playwright install chromium
npm run test:e2e
```

The browser suite starts an isolated authenticated API and Vite by default. Use `CODEBASEBRAIN_E2E_PYTHON` for a virtual environment interpreter or `CODEBASEBRAIN_E2E_BROWSER` for a local Chromium-compatible executable. To test a running deployment, set `CODEBASEBRAIN_E2E_URL` to its UI URL, enable authentication, and copy `tests/fixtures/browser` to `browser-fixture` under the deployment's local source root. The GitHub Actions frontend job runs the suite against an authenticated MySQL, FastAPI, and Nginx Compose deployment.

The offline regression suite runs in GitHub Actions. The hybrid evaluation requires the semantic dependencies and uses the same five Flask questions for either index. The lexical benchmark compares legacy and module-aware indexes built from local Flask, Click, and Jinja source. Click and Jinja can come from installed distributions or source directories passed with `--click` and `--jinja2`. The benchmark checks the answer's expected symbol, source file citation, and two source-derived facts for each case. The existing demos under the repository root can still be run directly.

### Incremental indexing benchmark

The benchmark stages source copies of Flask `d318b683` and GNM `90ba15b`. It adds, modifies, deletes, and renames one Python file each, including a new call across modules. Both update paths use the identical edited snapshot. Each worker is a fresh process. Wall time includes process startup and index writing. Peak RSS is the worker's peak resident memory. Git downloads and initial source staging are outside these measurements.

```sh
python -m tests.benchmark_incremental --flask data/repositories/flask/src/flask --gnm .local/phase7-gnm
python -m tests.benchmark_incremental --flask data/repositories/flask/src/flask --gnm .local/phase7-gnm --embeddings
```

The second command requires the cached MiniLM model. The benchmark checks byte-for-byte parity of the five JSON index artifacts, compares lexical top-five rankings against four expected symbols for each repository, and checks semantic vector parity when enabled.

| Repository and mode | Clean full wall time | Incremental wall time | Peak RSS, full → incremental | Documents reused | Embeddings reused |
| --- | ---: | ---: | ---: | ---: | ---: |
| Flask, lexical | 2.11 s | 2.05 s | 41.3 → 41.8 MiB | 382 / 407 | Disabled |
| GNM, lexical | 20.15 s | 28.13 s | 220.7 → 227.0 MiB | 4,253 / 4,261 | Disabled |
| Flask, MiniLM | 109.59 s | 43.35 s | 711.6 → 516.2 MiB | 382 / 407 | 404 / 407 (99.26%) |
| GNM, MiniLM | 2,291.50 s (interrupted host) | 41.37 s | 931.7 → 737.3 MiB | 4,253 / 4,261 | 4,258 / 4,261 (99.93%) |

Flask's MiniLM update reduced wall time by **60.44%** in this run. GNM's lexical update took **39.60% longer** than the clean rebuild. The edited files reached every Flask module and most GNM modules through their import connections. The GNM clean MiniLM rebuild completed across a tool-host interruption, so its elapsed time is unsuitable for a speedup estimate. The initial GNM MiniLM build, before the controlled edits, took 602.97 s.

Incremental and clean builds matched byte-for-byte across all five JSON index artifacts, with identical top-five lexical rankings and Recall@5 of 4/4 per repository. Maximum absolute differences between the incremental and clean MiniLM vectors were `5.96e-8` for Flask and `7.45e-8` for GNM.

### Code change impact analysis

Open **Impact Analysis** to select a symbol or an entry from the latest change list. You can restrict results to callers, choose a depth from 1 to 10, and return up to 100 symbols. Each result has a source path explaining the relationship. Call, import, and inheritance edges are static evidence. Containment paths and route or test labels are inferred. Results from the previous snapshot are labeled as historical, including the callers of deleted symbols. The unresolved list includes dynamic or unsupported relationships observed within the indexed scopes. Static evidence alone cannot establish runtime breakage.

The first index with impact data establishes a baseline. Re-index after changing the source to compare against that baseline. GitHub comparisons use changed paths and available rename metadata from the Git diff, then compare Python definitions. Local comparisons use source snapshots. Formatting-only edits can leave definitions unchanged. Definition renames are inferred only for unambiguous matching shapes or tracked file moves. The analyzer recognizes literal route decorators on locally declared Flask and FastAPI applications or routers, and test definitions named by common Python conventions. Runtime route registration, dynamic dispatch, and arbitrary Git revision ranges are outside this view.

```sh
curl 'http://127.0.0.1:8000/api/v1/repositories/REPOSITORY_ID/impact/changes'
curl 'http://127.0.0.1:8000/api/v1/repositories/REPOSITORY_ID/impact?change_id=0&relation=callers&depth=4&limit=30&index_job_id=INDEX_JOB_ID'
```

Use the active `index_job_id` returned in the change list to guard against publishing a new index between requests. For authenticated deployments, add the same bearer header used for repository queries.

The controlled benchmark makes one static edit per checkout and compares results with caller lists taken from the source before running the analyzer. Flask was scoped to `src/flask` at `d318b683`, Requests to `src/requests` at `76dfda3`, and GNM to its root at `90ba15b`. Each result uses the specified caller depth. Cold latency includes loading both graph snapshots and the first analysis. Warm latency is the median of 25 repeated analysis calls. Peak RSS is for the fresh analysis process, excluding indexing and HTTP.

| Repository | Impact target | Correct / expected / reported | Precision | Recall | Cold | Warm median | Peak RSS |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Flask | `Flask.dispatch_request`, depth 2 | 2 / 2 / 2 | 100% | 100% | 154.67 ms | 0.048 ms | 52.1 MiB |
| Requests | `api.request`, depth 1 | 7 / 7 / 7 | 100% | 100% | 62.13 ms | 0.060 ms | 52.6 MiB |
| GNM | `gnm_landmarks.load_landmarks`, depth 1 | 4 / 4 / 4 | 100% | 100% | 278.22 ms | 0.113 ms | 110.4 MiB |

These measurements cover three reviewed caller sets. They do not estimate accuracy for dynamic calls, endpoint or test discovery, or repository-wide change impact.

```sh
python -m tests.benchmark_impact --flask data/repositories/flask/src/flask --requests .local/phase8-requests/src/requests --gnm .local/phase7-gnm
```

### Evidence verification and abstention

The browser captures below use the same local Jinja 3.1.6 source index. The first shows the verified named-template answer and a line-level citation. The second shows an abstention when the static graph cannot verify a proposed call to `Template.render`.

![CodebaseBrain verifying Jinja's named-template lookup with evidence for each source claim](docs/screenshots/evidence-verified-answer.png)

![CodebaseBrain abstaining from an unsupported Jinja dependency claim and explaining why](docs/screenshots/evidence-abstention.png)

The API and default CLI derive claims from Python definitions, source statements, or direct static calls, imports, and inheritance edges. Each source claim carries the matching excerpt and line range. Graph evidence includes the source and target identities and where the edge was indexed. A citation check establishes that the file, symbol, range, and excerpt match the active snapshot. The claim verifier separately checks what the source or graph supports. Static evidence cannot establish runtime behavior or prove that an absent edge never occurs.

Ask a specific question such as `What does requests.api.get return?` or `Does calculations.process call calculations.calculate?`. Qualify names that are ambiguous. Use separate questions or clauses to get a partial answer when some evidence is missing. The result's `evidence_status` is `answered`, `partial`, or `abstained`. The frontend shows each supported claim and the reason for any unsupported part. To validate existing citations, send the recorded `index_job_id` and the `citations` array to the verification endpoint. Saving citations requires the active snapshot ID. Previously saved answers remain available as historical notes.

The local evaluation used six manually reviewed questions each for Flask `d318b683`, Requests `76dfda3`, Jinja 3.1.6, and GNM `90ba15b`. It covered answerable, unanswerable, ambiguous, misleading, out-of-scope, and partial requests. Claim precision was checked against predefined source facts and dependency relationships. Citation validity was checked against the indexed text separately. Latency covers retrieval and verification on loaded indexes, with three repetitions per question. It excludes indexing and HTTP.

| Metric | Observed result |
| --- | ---: |
| Supported-claim precision | 16 / 16 |
| Citation validity | 24 / 24 |
| False acceptance among unsupported parts | 0 / 20 |
| Correct full abstentions | 16 / 16 |
| Correct answer status | 24 / 24 |
| Answerable parts covered | 8 / 8 |
| Median and p95 latency | 2.75 ms and 31.13 ms |

These results describe the 24 reviewed questions. The verifier has limited natural-language coverage and abstains on unsupported intents, ambiguous symbols, and unverified graph relationships. The earlier Jinja answer left the single-name and multi-name loaders tied. The verifier now prefers a documented lookup-by-name contract for this intent and returns evidence from `Environment.get_template`. The original answer benchmark improved from 8/9 to 9/9 in both index formats, with the same retrieval ranks.

```sh
python -m tests.benchmark_evidence --flask data/repositories/flask/src/flask --requests .local/phase8-requests/src/requests --jinja PATH_TO_JINJA_SOURCE --gnm .local/phase7-gnm
```

## Current limits

Module-aware analysis follows statically identifiable absolute and relative imports within the indexed tree, including common aliases and re-exports. Import edges record syntax even when an import is conditional. Call edges carry the kind of evidence used to resolve them. Calls through unknown objects, competing receiver overrides, and ambiguous bindings stay unresolved. The graph cannot establish runtime behavior involving monkey-patching, custom import hooks, or dependencies outside the indexed tree. See [STATE.md](STATE.md) and [DEVELOPMENT_LOG.md](DEVELOPMENT_LOG.md) for measured results and open work.

The scoped performance results leave open how well ranking handles unnamed symbols on full repositories. The Compose deployment is designed for loopback use. Browser sessions stay in memory, and registration is available to clients that can reach the authenticated service. A source can be registered once per deployment.

## License

Original CodebaseBrain code and documentation are available under the [MIT License](LICENSE), copyright 2026 CodebaseBrain contributors. Third-party material remains subject to its upstream terms. The bundled Flask index includes the [Flask license notice](data/indexes/FLASK-LICENSE.txt).

## Maintenance

v1.5.0 completes the planned development phases. Maintenance focuses on reproducible bugs, security and dependency updates, and documentation. The [project state](STATE.md) records the verification and known limits.
