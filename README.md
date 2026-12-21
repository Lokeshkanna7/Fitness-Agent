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

## Choose how to run Form

| Mode | Where inference happens | API key needed? | Laptop must be running? |
|---|---|---|---|
| Local, manual tracking | No language model | No (USDA search optional) | Yes |
| Local, Ollama AI Coach | Your machine | No LLM API key | Yes |
| Local, OpenAI / Gemini / Claude | Provider's cloud | One provider key | Yes |
| Hosted private web app, built-in rules | No language model | No (USDA search optional) | No |
| Hosted private web app, OpenAI / Gemini / Claude | Render calls provider | One provider key, server-side | No |

Start with local SQLite and manual tracking to verify the application. Then enable Ollama or one optional cloud provider. You do not need all three API keys or any paid provider to use the core tracker. In hosted mode the default "Built-in rules" option is not an LLM; it handles supported commands, not arbitrary conversation.

- [Run locally](#run-locally)
- [Use Ollama locally](#3-optional-ollama--streamlit)
- [Connect OpenAI, Gemini or Claude](#optional-cloud-ai-openai-gemini-or-claude)
- [Access from phone or laptop with hosting](#hosted-ai-and-mobile-access)
- [Troubleshooting](#troubleshooting)

## Run locally

### Prerequisites

- Python **3.12** (recommended/tested), Node.js **22 or 24 LTS** and npm, Git.
- Optional: [Ollama](https://ollama.com/) for local free-text coaching; [USDA API key](https://fdc.nal.usda.gov/api-key-signup/) for uncached nutrition lookup.
- PostgreSQL 16+ is optional for the local starter; the tutorial below uses a new SQLite database. Do not expose local servers to the network.

### 0. Clone the source

On the GitHub repository page containing this README, select **Code → HTTPS** and copy its clone URL. Run the appropriate command from a folder where you want a new project directory. No deployment account is required for local use.

Windows PowerShell:

```powershell
$repoUrl = Read-Host "Paste the HTTPS clone URL from GitHub's Code menu"
git clone $repoUrl form-fitness-agent
cd form-fitness-agent
```

macOS/Linux (Bash):

```bash
read -r -p "Paste the GitHub HTTPS clone URL: " repo_url
git clone "$repo_url" form-fitness-agent
cd form-fitness-agent
```

Alternatively use **Code → Download ZIP**, extract it, then open that project folder. The root should contain `app.py`, `api/`, `database/`, `frontend/` and `requirements.txt`. These instructions assume a fresh clone, not an existing personal deployment. If cloning fails, verify the URL, repository access and Git installation.

Check dependencies first:

```shell
git --version
node --version
npm --version
```

On Windows, also check `py -3.12 --version`. On macOS/Linux, check `python3.12 --version`.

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

### macOS / Linux (Bash) — alternative to Windows steps 1 and 2

Terminal 1, project root:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pytest -q
export FITNESS_DEPLOYMENT=local
export FITNESS_AUTH_MODE=local
export FITNESS_ENABLE_CLOUD_MODELS=0
unset FITNESS_DATABASE_URL  # fresh SQLite instance only
export FITNESS_API_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
# Display privately and copy only to the second local terminal.
printf '%s\n' "$FITNESS_API_TOKEN"
# Optional: configure USDA before launching, without echoing its key.
# read -rs -p "USDA API key: " USDA_API_KEY; echo
# export USDA_API_KEY
python -m uvicorn api.main:app --host 127.0.0.1 --port 8000
```

Terminal 2, project root:

```bash
cd frontend
export FITNESS_DEPLOYMENT=local
export FITNESS_AUTH_MODE=local
read -rs -p "Paste the same backend API token: " FITNESS_API_TOKEN; echo
export FITNESS_API_TOKEN
npm ci
npm run dev
```

Open http://127.0.0.1:3000. Keep both terminals running. Keep the local token private and do not share your terminal output. The environment variables last for the current shell; new shells need to be configured again. Do not assume that placing a `.env` file in the project automatically loads its values into FastAPI. On Windows, if activating the virtual environment is blocked, use `.\.venv312\Scripts\python.exe` directly instead of changing system-wide execution policy.

### 3. Optional Ollama / Streamlit

Install Ollama, then pull a model:
```shell
ollama pull qwen3:4b
ollama list
```
Install Ollama using the [official downloads](https://ollama.com/download), then run the commands above. The application currently allows `qwen3:4b` and `qwen3:8b`; use 4B first and optionally download 8B if your machine has enough resources.

```shell
ollama run qwen3:4b
```

Send a simple test prompt, then use `/bye` to exit the interactive CLI. Leave the Ollama application/service running. If it is not already running, use `ollama serve` in a separate terminal. Test the loopback API:

```powershell
# PowerShell
Invoke-RestMethod http://127.0.0.1:11434/api/tags
```

```bash
# Bash
curl http://127.0.0.1:11434/api/tags
```

Select **Ollama (local)** and the downloaded model on the AI Coach page. No LLM API key or billing account is required with these local models. The backend adapter uses `http://127.0.0.1:11434/api/chat`; the deployed Render server cannot reach your laptop at that address. Do not expose port 11434 or disable authentication or network protections to reach it from the internet. For lower-resource machines, manual forms and deterministic coach commands remain usable even if model inference is unavailable. Optional original Streamlit interface (run from project root with the active Python environment):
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

## Optional cloud AI: OpenAI, Gemini or Claude

Use this section only if you want the coach to answer broader natural-language requests or use AI while the hosted application is running independently of your laptop. Core tracking, supported deterministic commands and USDA lookup do not require an LLM key.

**Security and privacy first:** With a cloud provider selected, the app can send your current prompt, up to eight recent eligible stored messages and relevant tool results (such as recorded nutrition or workouts) to that provider. Read its data handling terms, use only approved data and do not send unnecessary personal details. Do not send sensitive/personal information to unpaid Gemini services: [Gemini API terms](https://ai.google.dev/gemini-api/terms). Use a separate instance containing only synthetic records for free-tier Gemini testing; changing the prompt alone is insufficient if conversation history or tools can include real records. The coach is for general fitness logging and informational assistance, not diagnosis or medical advice. Review terms and privacy before using even a paid provider with personal records.

### A. Obtain one provider key

| Provider | Get a key | Model ID example | API used by Form |
|---|---|---|---|
| OpenAI / GPT | [OpenAI API keys](https://platform.openai.com/api-keys) | `gpt-5.4-mini-2026-03-17` | Chat Completions with native tools |
| Google Gemini | [Google AI Studio API keys](https://aistudio.google.com/apikey) | `gemini-3.5-flash-lite` | GenerateContent with function declarations |
| Anthropic Claude | [Claude Console](https://platform.claude.com/) | `claude-haiku-5-5` | Messages API with native tools |

Create/select your own provider project, generate a dedicated API key, review access, data terms, rates, and configure billing or available credits if required. API billing is separate from ChatGPT, Gemini or Claude consumer subscriptions. No subscription alone guarantees API access or free API calls.

Model IDs above are examples from official model documentation as of December 2026, **not live compatibility guarantees**. Choose a model available in your account that supports the named endpoint and function/tool calls. Model availability and pricing change. OpenAI: [model docs](https://developers.openai.com/api/docs/models) and [quickstart](https://developers.openai.com/api/docs/quickstart); Gemini: [models](https://ai.google.dev/gemini-api/docs/models); Claude: [model docs](https://platform.claude.com/docs/en/about-claude/models/overview). The integration is implemented with HTTPS requests using httpx; no extra provider-specific Python SDK is needed. All adapters were tested using mocked responses, not every live model. Older models may retire, newer models may need adapter adjustments. For example, the GPT-6 family requires Responses for tool calling except GPT-6 Luna with explicit `reasoning_effort: "none"` on Chat Completions; the existing adapter does not set that field. Do not swap in a GPT-6 model without adapting and testing the provider code.

### B. Set your provider in the local backend terminal (Windows)

Stop FastAPI with Ctrl+C but keep the existing Python virtual environment active and preserve the local database/auth settings from the previous section. For testing, start with an empty/synthetic local instance. Enable cloud models and conservative caps:

```powershell
$env:FITNESS_ENABLE_CLOUD_MODELS = "1"
$env:FITNESS_CLOUD_DAILY_CALLS = "10"
$env:FITNESS_CLOUD_TURN_CALLS = "4"
$env:FITNESS_CLOUD_OUTPUT_TOKENS = "2048"
```

Run **only the block for your chosen provider**. Each prompt accepts your API key without displaying it. Do not replace the prompt code with a real hardcoded key.

**OpenAI (GPT)**

```powershell
$env:OPENAI_API_KEY = [System.Net.NetworkCredential]::new("", (Read-Host "OpenAI API key" -AsSecureString)).Password
$env:OPENAI_MODEL = "gpt-5.4-mini-2026-03-17"
```

**Google Gemini (synthetic data only on unpaid tier)**

```powershell
$env:GEMINI_API_KEY = [System.Net.NetworkCredential]::new("", (Read-Host "Gemini API key" -AsSecureString)).Password
$env:GEMINI_MODEL = "gemini-3.5-flash-lite"
```

**Anthropic Claude**

```powershell
$env:ANTHROPIC_API_KEY = [System.Net.NetworkCredential]::new("", (Read-Host "Anthropic API key" -AsSecureString)).Password
$env:ANTHROPIC_MODEL = "claude-haiku-5-5"
```

Confirm model access in your provider's console. If previously configured providers should be disabled, remove their key variables from this backend shell (e.g. `Remove-Item Env:OPENAI_API_KEY -ErrorAction SilentlyContinue` if you are not using OpenAI).

Restart the backend from this **same terminal**:

```powershell
python -m uvicorn api.main:app --host 127.0.0.1 --port 8000
```

Leave the Next.js terminal running. If the frontend was stopped, restart it using the same token/auth mode as before. No changes to the frontend provider secrets are necessary.

### C. macOS / Linux (Bash)

Use your active backend shell, stop FastAPI and preserve the existing deployment/auth/database settings. Configure the caps and choose one provider:

```bash
export FITNESS_ENABLE_CLOUD_MODELS=1
export FITNESS_CLOUD_DAILY_CALLS=10
export FITNESS_CLOUD_TURN_CALLS=4
export FITNESS_CLOUD_OUTPUT_TOKENS=2048

```

Run only the block for your chosen provider:

**OpenAI (GPT)**

```bash
read -rs -p "OpenAI API key: " OPENAI_API_KEY; echo
export OPENAI_API_KEY
export OPENAI_MODEL=gpt-5.4-mini-2026-03-17
```

**Google Gemini (synthetic data only on unpaid tier)**

```bash
read -rs -p "Gemini API key: " GEMINI_API_KEY; echo
export GEMINI_API_KEY
export GEMINI_MODEL=gemini-3.5-flash-lite
```

**Anthropic Claude**

```bash
read -rs -p "Anthropic API key: " ANTHROPIC_API_KEY; echo
export ANTHROPIC_API_KEY
export ANTHROPIC_MODEL=claude-haiku-5-5
```

Unset other provider key variables if you do not want those providers available. Restart FastAPI from the configured terminal:

```bash
python -m uvicorn api.main:app --host 127.0.0.1 --port 8000
```

### D. Select and test AI Coach

1. Open http://127.0.0.1:3000 (or your own hosted canonical HTTPS website).
2. Open **AI Coach**, start a new conversation in a synthetic-data instance and select the configured provider from **AI provider**.
3. Read and check the cloud-processing consent for that message. Consent is required for every cloud message, not just the first one.
4. Try: "What foods are recorded in my catalog?" in the synthetic instance. Review the response and the displayed **Cloud usage and limits** counter. This exercises the model-backed route; a supported deterministic meal log or weekly summary might intentionally consume zero provider calls.
5. Try a sample meal request and inspect the portion, source and draft before confirming. Cloud models cannot confirm a write on your behalf.

Reloading the page defaults to local Ollama or built-in rules in hosted mode. Select your cloud provider again when needed. The provider is unavailable if the backend flag is off or a key/model is missing. The status page can show configuration without proving the provider key/model actually works.

### E. Cost limits and disabling cloud calls

| Setting | Default | Meaning |
|---|---:|---|
| `FITNESS_ENABLE_CLOUD_MODELS` | `0` (unset) | Cloud provider calls disabled |
| `FITNESS_CLOUD_DAILY_CALLS` | 10 | Attempt limit per UTC day across all enabled cloud providers, including failures (1–1000) |
| `FITNESS_CLOUD_TURN_CALLS` | 4 | Maximum provider requests per message (1–6) |
| `FITNESS_CLOUD_OUTPUT_TOKENS` | 2048 | Output cap per model request (128–8192; may include reasoning tokens) |

One conversation message may require several model calls to retrieve data and summarize results. Attempts and reported token usage are tracked persistently in SQLite or the PostgreSQL usage ledger. If desired, set the matching `OPENAI_INPUT_USD_PER_MILLION` and `OPENAI_OUTPUT_USD_PER_MILLION` (or `GEMINI_...` / `ANTHROPIC_...`) to current numeric rates for estimated cost. Leave absent if unsure. The app's limits/estimate are **not a hard spending ceiling**, and may omit some provider-specific charges/discounts. Review actual usage and configure project-level limits/alerts where offered. Pricing: [OpenAI](https://openai.com/api/pricing/), [Gemini](https://ai.google.dev/gemini-api/docs/pricing), [Claude](https://platform.claude.com/docs/en/about-claude/pricing).

To disable cloud models, stop FastAPI, set `FITNESS_ENABLE_CLOUD_MODELS=0` in your backend shell (PowerShell: `$env:FITNESS_ENABLE_CLOUD_MODELS = "0"`; Bash: `export FITNESS_ENABLE_CLOUD_MODELS=0`), optionally remove the provider key variables and restart. Manual tracking remains available; there is no automatic paid fallback. Do not delete usage databases to reset quotas.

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
| OPENAI_API_KEY / OPENAI_MODEL | Backend only | OpenAI key and exact model ID |
| GEMINI_API_KEY / GEMINI_MODEL | Backend only | Gemini key and exact model ID |
| ANTHROPIC_API_KEY / ANTHROPIC_MODEL | Backend only | Claude key and exact model ID |
| FITNESS_CLOUD_DAILY_CALLS / FITNESS_CLOUD_TURN_CALLS / FITNESS_CLOUD_OUTPUT_TOKENS | Backend only | Attempt and output-token caps |

For additional provider implementation details, see [Phase 9A](docs/phase9a_providers.md).

## Hosted AI and mobile access

For fully independent phone/laptop use, deploy **your own authenticated private instance** (Vercel frontend + Render FastAPI + Neon PostgreSQL) using the [cloud staging guide](docs/phase10a_cloud_staging.md). Keep production credentials and personal records separate from any public demo and GitHub repository. The current system is single-owner; publishing the source does not grant access to the owner's hosted records.

1. Create a new dedicated Neon staging database and provision its owner following the guide. Verify TLS, backups, access controls and synthetic-record workflows first.
2. Deploy FastAPI to Render and the Next.js frontend to Vercel, with owner auth and the canonical HTTPS origin. Keep the server-side proxy secret identical between them and the database URL only on Render.
3. In [Render Dashboard](https://dashboard.render.com/), select your own backend service → **Environment → Edit**. Add the following values using the dashboard, not shell syntax or quotes.

| Environment variable on Render | Value |
|---|---|
| `FITNESS_ENABLE_CLOUD_MODELS` | `1` |
| `FITNESS_CLOUD_DAILY_CALLS` | `10` |
| `FITNESS_CLOUD_TURN_CALLS` | `4` |
| `FITNESS_CLOUD_OUTPUT_TOKENS` | `2048` |
| `OPENAI_API_KEY` + `OPENAI_MODEL` | Your own key and e.g. `gpt-5.4-mini-2026-03-17` |
| **OR** `GEMINI_API_KEY` + `GEMINI_MODEL` | Your own key and e.g. `gemini-3.5-flash-lite` |
| **OR** `ANTHROPIC_API_KEY` + `ANTHROPIC_MODEL` | Your own key and e.g. `claude-haiku-5-5` |

Choose one key/model pair first; the other rows are alternatives, not mandatory credentials. For an unpaid Gemini key, install only on a separate synthetic-data backend with no access to real records. Consider each provider's privacy and billing terms first. Do not replace the existing owner, TLS, database or proxy configuration. Click **Save and deploy** and verify deployment logs/health. See [Render environment variables](https://render.com/docs/configure-environment-variables). Do not put LLM keys in Vercel, browser JavaScript, `NEXT_PUBLIC_` variables, screenshots, or public source. A key never needs to be typed into the mobile app.

4. Open your **own stable Vercel production domain** from desktop or phone (not the generated preview alias and not the backend URL). Log in as your owner, select the configured AI provider in **AI Coach**, consent and run the synthetic-data test above.
5. On iOS Safari, use Share → Add to Home Screen (enable Open as Web App if available); on Android Chrome, menu → Install app or Add to Home screen. The PWA requires internet; it does not queue offline records.
6. Stop laptop servers and test the hosted app over mobile data. Allow for Render cold starts. No laptop Ollama connection is needed when a configured cloud model is selected.

The hosted default uses built-in rules; **it cannot automatically connect to Ollama on your laptop**. A remotely accessible local model would need a separately implemented, authenticated private connection and a laptop that stays awake and online. Never expose the unauthenticated Ollama port directly. Local SQLite/local PostgreSQL and Neon are separate databases; they do not automatically sync. Choose a single authoritative store after migration verification.

## Troubleshooting

| Symptom | Check / resolution |
|---|---|
| Python import errors / venv issues | Use Python 3.12, stop running servers before recreating a venv, reinstall requirements in a clean environment. |
| Frontend cannot reach API | Start FastAPI on `127.0.0.1:8000`; check `/health`. Keep both terminals alive. |
| Local token mismatch / 401 | Use the identical generated token and local auth mode in both terminals. A token is not an AI key. In owner mode use the provisioned website username/password instead. |
| Same-origin access only | Use `http://127.0.0.1:3000` locally or the exact configured HTTPS canonical frontend domain in production. Do not disable origin checks. Save production env changes and redeploy. |
| Ollama unavailable | Check Ollama is running, `ollama list` contains qwen3:4b/8b, and `http://127.0.0.1:11434/api/tags` works. Hosted deployment uses rules, not local Ollama. |
| Gemini/OpenAI/Claude unavailable in dropdown | Set the global enable flag plus the matching key and model in the backend environment; restart/redeploy FastAPI. Refresh browser. |
| Cloud auth / access error or provider rejected request | Check project billing/credits, key restriction, current model ID and compatible API/tool features. Do not paste keys or raw sensitive prompts into issue reports. |
| Cloud quota / 429 | Check app daily UTC limit and provider quota; wait for reset or reduce requests. No paid fallback is attempted. |
| Only a short built-in reply or no model usage | Select the configured cloud provider and consent; deterministic requests may not call a model at all. |
| Model truncation / invalid response / pending draft | Narrow the request, review or cancel pending action, and retry deliberately. A reasoning model may use output tokens for reasoning; changing cap can increase costs. Never bypass validation. |
| No cached food | Configure USDA or add a known reference manually, specify raw/cooked state and grams, and inspect selected foods. |
| Hosted preflight fails | Review sanitized logs and configuration (owner, schema, direct Postgres URI, trusted TLS, actual host, proxy secret). Never disable TLS or overwrite an existing database to fix a startup problem. |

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
