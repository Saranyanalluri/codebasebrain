# CodebaseBrain v1.0.1

CodebaseBrain helps developers understand an unfamiliar Python repository. It indexes definitions, imports, and statically resolved calls so you can ask how a feature works, inspect its dependencies, and check an answer against cited source lines. The bundled Flask index works immediately from the CLI.

## Features

- Register local Python directories or ingest public GitHub repositories. Track, cancel, and retry indexing jobs.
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

Captured from the deployed browser frontend using the browser test fixture and the public GNM repository.

![A CodebaseBrain answer with a primary citation and matching Python source](docs/screenshots/cited-answer.png)

![CodebaseBrain showing the source excerpt and static call edge for the selected symbol](docs/screenshots/dependency-graph.png)

![The deployed CodebaseBrain frontend showing a cited answer from the GNM shape package](docs/screenshots/gnm-cited-answer.png)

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

Omit `--query` for an interactive prompt. Answers use local repository evidence by default. An optional positional provider name enables model-generated answers.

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
4. Semantic embeddings use a per-index NumPy cache keyed to the document snapshot and pinned model revision. A changed or reordered document set triggers a rebuild. The tracked legacy `semantic_embeddings.npy` is kept with the original index artifacts. Current code writes and reads `code_documents.embeddings.npz`.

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
| `POST /repositories/{id}/jobs` | Start indexing and return `202` with a job location |
| `GET /repositories/{id}/jobs`, `GET /jobs/{id}` | List jobs or inspect progress, status, and failure details |
| `POST /jobs/{id}/cancel` | Request cancellation and return `202` |
| `POST /repositories/{id}/query` | Get a deterministic answer, source citations, and ranked retrieval evidence (records query history) |
| `GET /repositories/{id}/queries`, `GET /queries/{query_id}`, `DELETE /queries/{query_id}` | List, inspect, or delete persisted query history |
| `POST /repositories/{id}/saved-answers` | Save an answer with normalized citation metadata and return `201` |
| `GET /repositories/{id}/saved-answers`, `GET /saved-answers/{answer_id}`, `DELETE /saved-answers/{answer_id}` | List, inspect, or delete saved answers |
| `GET /repositories/{id}/symbols?q=...` | Search indexed names and source paths |
| `GET /repositories/{id}/symbols/{document_id}/source` | Get the indexed excerpt and its source lines |
| `GET /repositories/{id}/graph?symbol_id=...` | Inspect graph edges and their endpoint nodes |

List and graph routes accept `offset` and `limit`. Requests that fail return an `error` object containing `code`, `message`, and validation `details`. Failed indexing jobs keep their error details in the job record. Progress reports completed stages. A failed or cancelled rebuild leaves the last published index queryable. The source route accepts the query response's `index_job_id` to detect stale citations after a rebuild. The `primary_citation_document_id` identifies the cited control-flow source when the answer generator selects one. The remaining citations are retrieved evidence.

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

Install Docker Desktop on Windows or macOS, or Docker Engine with the Compose plugin on Linux. Clone this repository and run the following commands from the project root.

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

The UI is at `http://127.0.0.1:5173` and FastAPI is at `http://127.0.0.1:8000`. Set `CODEBASEBRAIN_UI_PORT` or `CODEBASEBRAIN_API_PORT` to use different loopback ports. Set `CODEBASEBRAIN_REPOSITORIES_DIR` to change the read-only source mount.

In the UI, create an account, register a directory under the source mount, and select **Index**. After the job succeeds, ask a question, open **Inspect Graph** on a citation, and use **Save Answer** to keep it in **History & Saved**. For public GitHub registration, leave **Subdirectory** blank to index the entire repository. Changing the repository URL clears the previous subdirectory. For a repository with larger Python files, set `CODEBASEBRAIN_MAX_FILE_BYTES` in `.env` and re-run `docker compose up --wait`.

For host development, use Python 3.12 and Node.js 22. Run `python3.12 -m venv .venv` and `source .venv/bin/activate` on Linux/macOS, or `py -3.12 -m venv .venv` and `.\.venv\Scripts\Activate.ps1` on Windows. Then follow [Run the API](#run-the-api) and [Frontend](#frontend-react-typescript-tailwind-css).

## Verification

The v1.0.1 local verification passed 36 backend tests, including six live MySQL tests, the frontend production build, and four Playwright tests. The deployed browser checks below exercised the production Docker images. See [the development log](DEVELOPMENT_LOG.md) for the verification scope.

| Benchmark | Legacy or bundled | Module-aware rebuild |
| --- | ---: | ---: |
| Flask hybrid Recall@5 | 5/5 | 5/5 |
| Flask hybrid mean reciprocal rank | 0.667 | 0.650 |
| Flask, Click, and Jinja lexical Recall@5 | 9/9 | 9/9 |
| Three-repository lexical mean reciprocal rank | 0.889 | 0.833 |
| Citation-and-fact answer checks | 8/9 | 8/9 |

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
python -m tests.evaluate_retrieval --index-dir data/indexes-flask-rebuilt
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

## Current limits

Module-aware analysis follows statically identifiable absolute and relative imports within the indexed tree, including common aliases and re-exports. Import edges record syntax even when an import is conditional. Call edges carry the kind of evidence used to resolve them. Calls through unknown objects, competing receiver overrides, and ambiguous bindings stay unresolved. The graph cannot establish runtime behavior involving monkey-patching, custom import hooks, or dependencies outside the indexed tree. See [STATE.md](STATE.md) and [DEVELOPMENT_LOG.md](DEVELOPMENT_LOG.md) for measured results and open work.

The rebuilt index has lower mean reciprocal rank on the documented benchmark, and both versions missed the Jinja named-template answer check. The Compose deployment is designed for loopback use. Browser sessions stay in memory, and registration is available to clients that can reach the authenticated service. A source can be registered once per deployment.

## Roadmap

- Improve first-result ranking and expand the answer benchmark across more Python projects.
- Extend static analysis coverage and surface unresolved relationships in the UI.
- Evaluate deployment controls for shared or network-facing installations.
