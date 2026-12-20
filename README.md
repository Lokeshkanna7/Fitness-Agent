# Form — AI Fitness Agent

**A local-first, privacy-conscious fitness workspace with an optional AI coach.**

Form brings nutrition logging, workouts, weight and activity tracking, progress charts, and a conversational coach into one application. It started as a Python/Streamlit prototype and evolved into a responsive Next.js progressive web app backed by FastAPI and PostgreSQL.

> **Project status:** Private single-owner pilot (Phase 10B). Local workflows and hosted staging have been exercised. The cloud migration utility has been tested against disposable PostgreSQL databases; personal-data cutover requires separate verification. Public registration, multi-user hosting, wearable sync, reminders and offline logging are not implemented. Run your own local instance; there is no shared public demo account yet.

## Features

| Area | Capabilities |
|---|---|
| Dashboard | Daily nutrition totals, recorded activity, workouts, goals and quick access |
| Nutrition | USDA FoodData Central lookup, local cached catalog, manual foods, gram-based portions, meal preview/confirm, history edits and repeat meals |
| Workouts | Exercise catalog, routine builder, completed sets, reps and load, workout history and progression |
| Profile | Measurements, preferences, goal and deterministic energy/macronutrient estimates stored with effective dates |
| Progress | Seven-day and previous-week comparisons, nutrition vs historical targets, weight/steps and training charts |
| AI Coach | Structured tool calls, source-backed food matching, clarification, persistent conversations, recoverable pending actions, explicit confirmation |
| Data & access | SQLite or PostgreSQL, JSON export, backup/migration utilities, private owner login, responsive/installable online PWA |

Manual tracking and supported deterministic coach commands do not require a paid language model. Nutrition estimates are informational and not medical advice.

## Architecture

```mermaid
flowchart TD
    A["Laptop / Phone browser • PWA"] --> B["Next.js / React / TypeScript"]
    B --> C["Server-side Next.js API proxy"]
    C --> D["FastAPI /api/v1"]
    D --> E["Validated Python domain services"]
    D --> F["Coach: deterministic routes + model adapter"]
    F --> G["Allowlisted, typed tools"]
    G --> E
    F -. optional .-> H["Ollama locally / approved hosted LLM"]
    E --> I["SQLAlchemy repositories"]
    I --> J[("SQLite locally / PostgreSQL for owner deployment")]
    E --> K["USDA FoodData Central adapter"]
    K -. approved reference foods .-> I
    L["Streamlit local prototype / fallback"] --> E
```

The deployed pilot separates the Next.js site (Vercel), FastAPI Docker service (Render), and managed PostgreSQL (Neon). The hosted app defaults to built-in rules rather than laptop Ollama. A shared server-side proxy secret and canonical HTTPS origin protect the backend; no database or model credential is shipped to the browser. The Streamlit fallback uses local SQLite and must not be used as a second write source after switching to PostgreSQL.

### Why these choices?

- **Python + deterministic services:** reproducible calculations and validated records, not generated nutrition numbers.
- **SQLite → PostgreSQL:** simple zero-server local prototype, then durable remote storage and transactional writes for authenticated multi-device access.
- **USDA + cached catalog:** provenance, reduced redundant lookups and a manual fallback for unmatched foods.
- **Ollama + provider adapters:** local inference first, optional OpenAI/Gemini/Claude when a user explicitly configures access, consents and accepts costs.
- **FastAPI + Next.js:** typed API contract and a polished responsive interface rather than directly coupling the website to an experimental UI.
- **PWA over native app initially:** one web codebase across laptop and phone; no app-store release required. Internet is required, and the service worker does not cache private records.
- **Simple tool registry over a multi-agent/vector stack:** predictable, auditable actions against structured SQL records; no need for a vector database or distributed orchestration for the current scope.

### How a meal is logged

```mermaid
flowchart LR
    A["Request / manual form"] --> B["Validate details"]
    B --> C["Catalog lookup"]
    C --> D{"Match?"}
    D -->|Unique| E["Calculate draft"]
    D -->|Missing| F["USDA / manual selection"]
    F --> E
    D -->|Ambiguous| G["Ask user to clarify"]
    G --> C
    E --> H{"Explicit confirmation?"}
    H -->|Yes| I["Atomic save"]
    H -->|No| J["Cancel / expire"]
    I --> K["Update recorded totals"]
```

Model outputs are treated as untrusted. A model can request an allowed tool and prepare a draft; it cannot bypass confirmation or invent a food ID. A saved action ID protects against repeated confirmation of the same draft.

## Run locally

### Prerequisites

- Python **3.12** (recommended/tested), Node.js **22 or 24 LTS** and npm, Git.
- Optional: [Ollama](https://ollama.com/) for local free-text coaching; [USDA API key](https://fdc.nal.usda.gov/api-key-signup/) for uncached nutrition lookup.
- PostgreSQL 16+ is optional for the local starter; the tutorial below uses a new SQLite database. Do not expose local servers to the network.

Clone the repository from its GitHub **Code** menu (or download its source ZIP), extract it, and open a terminal in the project root. The root should contain `app.py`, `api/`, `database/`, `frontend/` and `requirements.txt`.

### 1. Backend — Windows PowerShell

```powershell
py -3.12 -m venv .venv312
.\.venv312\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pytest -q

# Fresh SQLite local instance only; do not unset a real DB connection in a running app.
$env:FITNESS_DEPLOYMENT = "local"
$env:FITNESS_AUTH_MODE = "local"
$env:FITNESS_ENABLE_CLOUD_MODELS = "0"
Remove-Item Env:FITNESS_DATABASE_URL -ErrorAction SilentlyContinue
$env:FITNESS_API_TOKEN = (python -c "import secrets; print(secrets.token_urlsafe(32))")
$env:FITNESS_API_TOKEN | Set-Clipboard
# Optional: prompt for your USDA key without echoing it.
# $env:USDA_API_KEY = [System.Net.NetworkCredential]::new("", (Read-Host "USDA key" -AsSecureString)).Password
python -m uvicorn api.main:app --host 127.0.0.1 --port 8000
```

Keep Terminal 1 running. The generated API token is an app-local authentication secret, not an OpenAI or USDA key. It must match the one used by the website. The fresh app initializes its own `data/fitness.db`; no real data is included in the repository.

### 2. Frontend — second PowerShell terminal

```powershell
cd frontend
$env:FITNESS_DEPLOYMENT = "local"
$env:FITNESS_AUTH_MODE = "local"
$env:FITNESS_API_TOKEN = [System.Net.NetworkCredential]::new("", (Read-Host "Paste the backend API token" -AsSecureString)).Password
Set-Clipboard -Value ""
npm ci
npm run dev
```

Open **http://127.0.0.1:3000**. On Windows use `npm.cmd` if PowerShell blocks the npm script. The backend health endpoint is http://127.0.0.1:8000/health; local Swagger docs are at http://127.0.0.1:8000/docs. For Swagger's protected routes, authorize with the local token. Never deploy token mode publicly.

**macOS/Linux equivalents:** create/activate the environment using `python3.12 -m venv .venv` and `source .venv/bin/activate`; install dependencies and run the same Python/npm commands. In each terminal set `export FITNESS_DEPLOYMENT=local` and `export FITNESS_AUTH_MODE=local`; generate one token with `export FITNESS_API_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"` in Terminal 1 and securely reuse the same value in Terminal 2. Keep paid models off.

### 3. Optional Ollama / Streamlit

Install Ollama, then pull a model:
```shell
ollama pull qwen3:4b
ollama list
```
Keep Ollama running locally; choose the installed model in AI Coach. For lower-resource machines, manual forms and deterministic coach commands remain usable even if model inference is unavailable. Optional original Streamlit interface (run from project root with the active Python environment):
```shell
python -m streamlit run app.py --server.address 127.0.0.1
```
Do not use Streamlit to write to an outdated SQLite database once PostgreSQL is authoritative.

### 4. Try the app

1. Open **Profile**, enter your own inputs, review estimates and save explicitly.
2. In **Nutrition**, search the food catalog, add a manual reference food or search USDA if configured. Check serving basis and preparation.
3. Compose a meal, review its draft, then confirm. Edit or repeat it from history.
4. In **Workouts**, select/create a routine or exercise, record completed sets/reps/load and confirm. Record weight or steps.
5. In **Progress**, choose a date window and inspect charts. Missing logs are not zero intake or activity.
6. In **AI Coach**, try “Log 200 g of cooked rice for lunch today” or “Show my weekly progress.” Review any USDA candidates and draft; only confirm after checking. Broader natural-language requests depend on available model inference.

## Private owner mode & cloud deployment (advanced)

Use a new empty PostgreSQL database and a dedicated non-superuser role; preserve existing data. See [database/auth migration](docs/phase9b_database_auth.md), [security and backups](docs/phase9c_security_backup.md), and [cloud staging](docs/phase10a_cloud_staging.md). For Phase 10B users, also see `docs/phase10b_cloud_migration.md` after applying the patch.

- Initialize schema v2 on a blank SQLite file, back it up, migrate with `python -m database.migrate_postgres --source <backup-path>` (set local `FITNESS_DATABASE_URL` on backend only).
- Provision a unique website password using `python -m api.owner --username <owner>`, apply `python -m database.phase9c_upgrade`, then set `FITNESS_AUTH_MODE=owner` on both services.
- For cloud: use a dedicated empty Neon staging database, Vercel production domain, and Render backend. Set production variables following the staging guide. Use `sslmode=verify-full` and a trusted CA; the full URL belongs only on the backend. Production startup verifies readiness and fails closed.
- The laptop-to-cloud utility (Phase 10B patch) requires a verified local backup, new empty direct Neon database, read-only preflight, explicit apply and a new owner password. It verifies row hashes in a single transaction and does not copy auth sessions. Test recovery and security before cutover.
- A phone can install the HTTPS PWA on its home screen. Free hosting may sleep or enforce quotas; check actual plan limits. The hosted model cannot call laptop Ollama automatically.

| Setting | Location | Purpose |
|---|---|---|
| FITNESS_DEPLOYMENT | Both servers | local or production |
| FITNESS_AUTH_MODE | Both servers | local token or owner |
| FITNESS_API_TOKEN | Both servers, local only | Shared local token |
| FITNESS_DATABASE_URL | Backend only | PostgreSQL URI; omit for local SQLite |
| USDA_API_KEY | Backend only | Optional food search |
| FITNESS_PROXY_SECRET | Both servers, production only | Shared private proxy credential |
| FITNESS_BACKEND_HOST | Backend, production | Assigned hostname only |
| FITNESS_SITE_ORIGIN | Frontend, production | Exact stable website HTTPS origin |
| FITNESS_API_BASE_URL | Frontend, production | Exact backend HTTPS origin |
| FITNESS_ENABLE_CLOUD_MODELS | Backend only | Off by default; enable only after budget and privacy review |

For optional provider setup, see [Phase 9A](docs/phase9a_providers.md). API costs are separate from chat subscriptions; rates and availability vary. Per-turn consent, attempt/token caps and estimated usage do not guarantee a hard dollar limit.

## Repository structure

```text
api/          FastAPI routes, validated schemas, auth and hosted startup
agent/        Tool registry, providers, routing, memory and usage controls
calculations/ Profile and deterministic estimate logic
database/     Schema, repositories, migrations and backup/recovery tools
nutrition/    Food catalog, USDA integration, meal services
fitness/      Workouts, activity and weight services
progress/     Aggregates and weekly analysis
frontend/     Next.js pages, charts, API proxy, PWA assets
tests/        Unit/integration/regression tests
docs/         Phase-by-phase specifications and developer guides
ops/          Deployment examples and backup tooling
app.py        Streamlit entry point
Dockerfile    Cloud FastAPI image
```

## Tests and continuous integration

```shell
python -m pytest -q
cd frontend
npm ci
npm run build
```

GitHub Actions runs Python tests, builds the frontend and checks both proxy routes are tracked. Historical recorded results: Phase 10A 148 passes (3 optional fixture skips expected); targeted real PostgreSQL staging/migration 10 passes; Phase 10B migration-specific 9 passes with disposable local PostgreSQL (8 passes/1 skip without the fixture). Results are historical snapshots, not an audit or an assertion that every future checkout passes. Live external providers are not covered by mocked adapter tests. Never point integration tests at your real fitness database.

## Privacy, limitations and roadmap

- **Private, one owner per installation:** no public signup, shared demo login, multi-tenant isolation, medical diagnosis, app-store build or offline record sync.
- The owner-session implementation, HTTPS, proxy protection, explicit previews and backup controls reduce risk but do not certify production security or regulatory compliance. Full script CSP, distributed ingress rate limiting, recovery drills and provider review are deployment gates.
- Use synthetic data for screenshots or demos. Never commit `data/`, `backups/`, database dumps, .env files, keys, tokens, personal records or chat history. Rotate any previously exposed credential, even if later removed from Git.
- Food data is estimated and may not match a specific recipe; incorrect preparation, incomplete nutrient data and missing observations are explicitly handled. General LLM answers may still be imperfect.
- Planned: final private migration acceptance, optional hosted model validation, opt-in reminders, improved coaching, monitoring/recovery automation and a separate synthetic-data public demo. No mandatory paid API or hosting commitment.

## Feedback

Try a fresh local instance and open a GitHub issue with the feature, expected behavior, actual behavior and reproducible steps. Use synthetic examples and remove secrets/personal records from screenshots and logs. Suggestions for UX, tracking workflows, reliability and architecture are welcome.

Built by **Lokesh Kanna Rajaram** as an end-to-end AI systems engineering project. A license must be selected by the repository owner before granting general redistribution rights; no license permission is implied by this README.
