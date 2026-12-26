# 🧠 OpenAnalyst

**An open-source, bring-your-own-key AI Data Analyst. Upload a dataset, ask questions in plain English, and get verified answers, charts, and reproducible code, using any LLM provider you choose, including fully local models.**

> **Status:** Beta. It works from upload to dashboard, and contributions are welcome: start with a [good first issue](https://github.com/Slok9931/OpenAnalyst/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22) and the [contribution guide](./CONTRIBUTING.md). [PLAN.md](./PLAN.md) shows what is next.
>
> **Name:** *OpenAnalyst* signals "open" (open source, open to any model provider).

![The demo: asking which region brings in the most revenue, the answer with its chart, and a dashboard](docs/images/demo.gif)

---

## ✨ Why OpenAnalyst?

Most "chat with your data" tools lock you into one model, hide how answers were produced, and send your data to a third party. OpenAnalyst is built around three ideas:

1. **Any model, your key.** OpenAI, Anthropic, Google Gemini, Mistral, Groq, OpenRouter, or local models through Ollama / any OpenAI-compatible endpoint.
2. **Trust through transparency.** Every answer shows the SQL/code that produced it. Numbers are computed by code, never by the LLM.
3. **Works well with small models.** Structured outputs, schema-aware prompting, validation, and a self-repair loop so that cheap and local models give reliable results.

### How good are the answers?

Measured on questions with known answers. Each score is the mean of three runs (two for `qwen3.8-27b`). The first four models run on your own computer.

| Model | Tidy data | Messy data | Joins | Asks when a question is vague |
|---|---|---|---|---|
| `qwen2.5-coder:1.5b` | 74% | 23% | 45% | 22 of 22 |
| `qwen2.5-coder:3b` | 80% | 44% | 45% | 22 of 22 |
| `qwen2.5-coder:7b` | 81% | 53% | 79% | 22 of 22 |
| `llama3.1:8b` | 76% | 44% | 55% | 22 of 22 |
| `gpt-oss-20b` (hosted) | – | 77% | – | 12 of 12 |
| `gpt-oss-120b` (hosted) | – | 81% | – | 12 of 12 |
| `qwen3.8-27b` (hosted) | – | 85% | – | 12 of 12 |

Before the app looked for vague questions itself, three of the four local models asked about none of them. Where the answers fail and how it is measured: [benchmarks](./docs/benchmarks.md).

---

## 🚀 Features

### Core
- 📁 Upload CSV, Excel, JSON, and Parquet files; each upload is converted to a typed Parquet dataset with DuckDB
- 🔍 Automatic data profiling: types, missing values, duplicates, outliers, distributions
- 💬 Natural-language chat with follow-up memory ("now split that by city")
- 📊 Interactive **Apache ECharts** visualizations, editable by chat ("make it a bar chart, top 10")
- 🧾 Transparent results: view, edit, and re-run the generated SQL/Python
- 📤 Export analyses as `.ipynb`, Python script, HTML, or PDF
- 💡 One-click insights, statistical tests and forecasts, computed from your data without a model
- 🧹 Suggested data fixes that you approve and can undo
- 📌 Dashboards: pin charts, drag to arrange, share a read-only link that expires
- 🧬 Combine up to four datasets in one question, with checked join columns
- ❓ Vague questions ("who is best?") are answered with choices instead of a guess
- 🔗 Import from PostgreSQL, MySQL and Google Sheets
- 📐 Metrics: define "revenue = SUM(price × quantity)" once and use it in every question

### Bring-your-own-key
- 🔑 Add keys for multiple providers and switch models per chat
- ✅ "Test connection" check with clear error messages
- 💲 Token and cost tracking per question
- ⚖️ Side-by-side model comparison on the same question
- 🏠 Local-first mode with Ollama (your data never leaves your machine)

### Reliability for small models
- 🧩 Schema-aware context: column profiles, sample values, user-written descriptions
- 🧱 Constrained output (JSON spec / tool calls / validated SQL) instead of free-form code
- 🔁 Automatic validate → execute → repair loop
- 🪜 Optional tiered fallback: small model first, escalate to a larger one if validation fails

### Safety
- 🛡️ Generated code runs in a **sandbox** (no network, CPU/memory/time limits)
- 🔒 API keys are never logged, and are encrypted at rest if stored server-side
- 🕶️ Optional masking of names, emails and phone numbers before anything is sent to a model

---

## 🏗️ Architecture

```
┌──────────────────────┐        HTTPS / SSE        ┌──────────────────────────────┐
│   Next.js + React    │ ◄───────────────────────► │        FastAPI backend       │
│  ECharts, TanStack Q │                           │                              │
│  Zustand, Tailwind   │                           │  Auth · Datasets · Chat API  │
└──────────────────────┘                           │            │                 │
                                                   │   ┌────────▼────────┐        │
                                                   │   │  Agent pipeline │        │
                                                   │   │ vague? → route →│        │
                                                   │   │ SQL → check/fix │        │
                                                   │   └───┬─────────┬───┘        │
                                                   │       │         │            │
                                                   │  ┌────▼───┐ ┌───▼─────────┐  │
                                                   │  │ LiteLLM│ │ Sandbox     │  │
                                                   │  │ layer  │ │ (DuckDB/Py) │  │
                                                   │  └────┬───┘ └─────────────┘  │
                                                   └───────┼──────────────────────┘
                                                           │
                          ┌──────────────┬─────────────────┼──────────────┐
                          ▼              ▼                 ▼              ▼
                       OpenAI        Anthropic          Gemini     Ollama / local
                                       ...any provider...

                Postgres (users, chats, metadata)  ·  Disk (uploads as Parquet)
```

**Request flow:** user question → vague? (then ask what is meant) → router (what kind of task?) → SQL generator → validator (`sqlglot` schema check) → read-only DuckDB → repair loop on failure → chart config + plain-English explanation → streamed to the UI.

---

## 🧰 Tech Stack

| Layer | Choice |
|---|---|
| Frontend | **Next.js** (App Router), React, TypeScript, Tailwind CSS, shadcn/ui, **Apache ECharts**, TanStack Query, Zustand |
| Backend | Python 3.11+, **FastAPI**, Pydantic v2, SQLAlchemy + Alembic |
| Data engine | **DuckDB** |
| LLM layer | **LiteLLM** (provider abstraction), structured outputs |
| Validation | `sqlglot`, Pydantic schemas |
| Database | PostgreSQL (SQLite for local dev) |
| Sandbox | A Docker container without network access (off by default, see [ADR 0002](./docs/decisions/0002-sandbox.md)) |
| Testing | pytest, Vitest, Playwright |
| DevOps | Docker Compose, Caddy, GitHub Actions |

---

## 📂 Project Structure

```
openanalyst/
├── backend/
│   ├── app/
│   │   ├── main.py              # FastAPI entrypoint
│   │   ├── api/v1/              # Routes: auth, datasets, ask, dashboards, providers, exports, ...
│   │   ├── core/                # Settings, security, sessions, logging, key redaction
│   │   ├── llm/                 # Providers, prompts, SQL writing and repair, vague questions
│   │   ├── data/                # DuckDB, profiles, SQL checks, joins, insights, forecasts, charts
│   │   ├── connectors/          # PostgreSQL, MySQL and Google Sheets imports
│   │   ├── exports/             # Notebook, script, HTML and PDF
│   │   ├── sandbox/             # Starts the container that runs Python
│   │   ├── billing/             # The optional Pro plan
│   │   ├── models/              # SQLAlchemy models
│   │   └── schemas/             # Pydantic request/response models
│   ├── benchmarks/              # Questions with known answers, and the reports
│   ├── demo/                    # Demo account and a stand-in model
│   ├── migrations/              # Alembic
│   ├── sandbox/                 # The image that runs Python
│   └── tests/
├── frontend/
│   ├── app/                     # Next.js routes and layouts
│   ├── src/
│   │   ├── views/               # One file for each page
│   │   ├── components/          # Answers, charts, tables, forms
│   │   ├── store/               # Zustand stores
│   │   └── api/                 # Typed API client, generated from the backend
│   ├── components/, kit/        # Design system and app shell
│   └── e2e/                     # Browser tests
├── deploy/                      # Caddy, backups, updates, Oracle Cloud
├── docs/                        # The documentation site
├── sample_data/                 # Demo datasets (usable without an API key)
├── docker-compose.yml
└── PLAN.md
```

---

## ⚡ Getting Started

### Prerequisites
- Python 3.11+
- Node.js 22.12+
- Docker (optional: for Python analysis, or to run everything in containers)
- An API key from any supported provider, **or** [Ollama](https://ollama.com) for local models

### 1. Clone
```bash
git clone https://github.com/Slok9931/OpenAnalyst.git
cd OpenAnalyst
```

### 2. Backend
```bash
cd backend
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
cp .env.example .env               # then edit values
alembic upgrade head                # create/update the application tables
uvicorn app.main:app --reload --port 8000
```
API docs: http://localhost:8000/docs

Authentication endpoints are available under `/api/v1/auth`: `POST /register`, `POST /login`, `POST /refresh`, `POST /logout`, and the protected `GET /me`. Signing in returns a short-lived access token and sets the session as an HTTP-only cookie, which only `/refresh` and `/logout` read. Send the access token as `Authorization: Bearer <access_token>` to protected API routes. Apply migrations with `alembic upgrade head` before using these endpoints.

### 3. Frontend
```bash
cd frontend
npm install
cp .env.example .env               # set NEXT_PUBLIC_API_URL=http://localhost:8000
npm run dev
```
App: http://localhost:5173

API types in `src/api/schema.d.ts` are generated from the backend. After changing a route or schema, run `npm run api:generate` in `frontend/` with the backend virtual environment activated, and commit the result.

### Look around with demo data

This fills one account, `demo@example.com`, with datasets, conversations, dashboards, metrics and usage. Running it again replaces that account's content and touches no other. Its password is public, so the script only runs on a local SQLite database.

```bash
# In backend/, with its virtual environment active
python -m demo.seed     # fill the account
python -m demo.model    # keep running: a stand-in model on port 8020, so questions get answers

# In frontend/
NEXT_PUBLIC_DEMO_LOGIN=1 npm run dev    # adds "Open the demo account" to the sign-in page
```

The stand-in picks SQL by simple rules and is not a language model. Without `NEXT_PUBLIC_DEMO_LOGIN`, sign in with the password `demo-password` and add your own model in Settings.

To give visitors of a public server something similar, see [Let people try it](docs/demo.md).

### 4. Or run everything with Docker
```bash
./deploy/init-env.sh            # once: creates .env with new secrets
docker compose up -d --build
```
Open http://localhost. This runs the app the way a public server does, with PostgreSQL. Database imports, Python analysis and models at your own address, such as Ollama, are off, so use steps 2 and 3 for those.

To put it on the internet, see [Deploy on Oracle Cloud](docs/deploy-oracle.md). It works the same on any Ubuntu server.

To show it to others from your own computer, add a temporary public link. It needs no Cloudflare account, changes on every restart, and works only while the computer is awake:

```bash
docker compose -f docker-compose.yml -f docker-compose.tunnel.yml up -d --build
docker compose -f docker-compose.yml -f docker-compose.tunnel.yml logs tunnel | grep trycloudflare.com
```

Then create your account and set `REGISTRATION_ENABLED=false` in `.env`, so strangers cannot sign up. Run the first command again to apply it.

### 5. First run
1. Create an account, open **Datasets** and upload a file, such as `sample_data/store_orders.csv`. Its profile and insights need no key.
2. Go to **Settings → Model providers**, add your API key (or an Ollama URL), and click **Test connection**.
3. Ask: *"Which region brings in the most revenue?"*

---

## ⚙️ Configuration

`backend/.env`

Provider connections can be checked with the protected `POST /api/v1/providers/test`. Send either `{"config_id": "..."}` for a saved configuration or `{"provider": "...", "model": "...", "api_key": "..."}`. The endpoint makes one tiny request and always answers `200` with `ok` and, on failure, an `error` whose `code` is one of `invalid_api_key`, `quota_exceeded`, `rate_limited`, `model_not_found`, `timeout`, `network_error`, `invalid_request`, `provider_error` or `unknown_error`, plus a plain-language `message`.

Model capabilities are available from the protected `GET /api/v1/models?provider=<id>` (chat models for a provider) and `GET /api/v1/models/capabilities?provider=<id>&model=<name>` (any model name, including custom or local ones). Each result reports `supports_json_schema`, `supports_tool_calling`, `supports_streaming`, `context_window` and `max_output_tokens`. `supports_json_schema` and `supports_tool_calling` are `null` when a model is not in the catalog, meaning unknown rather than unsupported. `source` says where the values came from (`catalog`, `provider_default` or `unknown`), and `context_window_is_upper_bound` is `true` for self-hosted servers, whose loaded context may be smaller than the model maximum.

Every recorded LLM call stores its provider, model, purpose, prompt/completion/total tokens, estimated cost in USD and latency in the `llm_calls` table (never prompts, answers or keys); run `alembic upgrade head` to create it. When a provider does not report usage, tokens are estimated locally and offline and flagged `estimated`. `cost.source` is `catalog` (priced from LiteLLM's model data), `local` (Ollama, free) or `unknown` (no price known, reported as `null` rather than zero). Costs are estimates and do not model discounts such as prompt caching or volume tiers. `GET /api/v1/usage/summary?days=<n>` returns your totals and a per provider and model breakdown, and `POST /api/v1/providers/test` now returns `usage` and `cost` for the test call.

Supported providers, error codes, retry and timeout behavior, and how to run the opt-in live tests are described in `docs/providers.md`. Retries cover rate limits, provider outages and connection errors; empty accounts, bad keys and missing models fail immediately.

Generate an encryption key with `python -c "from app.core.encryption import generate_encryption_key as g; print(g())"` from the `backend` directory. Stored provider keys are encrypted at rest and are never returned by the API; see `docs/decisions/0005-server-side-key-encryption.md` for the design and key rotation.

Backend configuration is loaded by Pydantic Settings from environment variables and `backend/.env` when the API runs from the backend directory. `CORS_ORIGINS` accepts a comma-separated list of origins.

| Variable | Description | Example |
|---|---|---|
| `DATABASE_URL` | App database | `postgresql+psycopg://user:pass@localhost/openanalyst` |
| `SECRET_KEY` | JWT signing secret | *(generate a long random string)* |
| `ENVIRONMENT` | `production` refuses to start with the default or a short `SECRET_KEY` | `development` |
| `REGISTRATION_ENABLED` | Whether new accounts can be created | `true` |
| `DEMO_MODE` | Adds **Try the demo** to the sign-in page: made-up data and no key. See [Let people try it](./docs/demo.md) | `false` |
| `CUSTOM_MODEL_ADDRESSES_ENABLED` | Lets users enter a model address, for Ollama and OpenAI-compatible servers. Set to `false` on a shared server, because the server calls the addresses users enter | `true` |
| `KEY_STORAGE_MODE` | `browser` (keys sent per request) or `server` (encrypted at rest) | `browser` |
| `ENCRYPTION_KEY` | Required if `KEY_STORAGE_MODE=server` | *(32-byte base64 key)* |
| `ENCRYPTION_KEY_PREVIOUS` | Comma-separated retired master keys, kept only while rotating | *(32-byte base64 keys)* |
| `LLM_MAX_RETRIES` | Retries for rate limits, provider outages and connection errors | `2` |
| `LLM_RETRY_BASE_DELAY_SECONDS` | First retry delay; later delays double with jitter | `1.0` |
| `SANDBOX_BACKEND` | `docker`, `e2b`, or `local-dev` (⚠️ unsafe) | `docker` |
| `DATABASE_CONNECTORS_ENABLED` | Lets users import tables from PostgreSQL and MySQL. Set to `false` on a shared server, because the server opens connections to the hosts users enter | `true` |
| `MAX_UPLOAD_MB` | Upload limit | `200` |
| `UPLOAD_STORAGE_DIR` | Local directory for uploaded dataset files | `./storage/uploads` |
| `MAX_REQUEST_SIZE_MB` | Maximum size for any request body | `200` |
| `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET` | Both keys turn on the Free and Pro plans. Without them every feature is free. See [Selling Pro](./docs/payments.md) | *(empty)* |
| `RAZORPAY_WEBHOOK_SECRET` | Lets Razorpay report payments and refunds | *(empty)* |
| `PRO_MONTHLY_INR`, `PRO_YEARLY_INR` | Prices in whole rupees | `499`, `4999` |
| `PRO_EMAILS` | Comma-separated accounts that always have Pro, such as your own | *(empty)* |
| `CORS_ORIGINS` | Allowed frontend origins | `http://localhost:5173` |
| `RATE_LIMIT_REQUESTS` | Requests allowed per client within the rate-limit window | `120` |
| `RATE_LIMIT_WINDOW_SECONDS` | Rate-limit window length in seconds | `60` |
| `CONVERSATION_RETENTION_DAYS` | Days to keep conversations nobody opened again. `0` means forever. See [What is kept](./docs/data.md) | `0` |
| `SENTRY_DSN` | Sends unexpected errors to Sentry or a compatible server. See [Monitoring](./docs/monitoring.md) | *(empty)* |
| `USAGE_RETENTION_DAYS` | Days to keep the log of model calls. `0` means forever | `400` |
| `UPLOADS_PER_HOUR` | Uploads and imports for each user. `0` means no limit, also below | `60` |
| `QUERIES_PER_HOUR` | Questions, queries and analyses for each user | `600` |
| `SANDBOX_MINUTES_PER_DAY` | Python analysis time for each user | `30` |
| `STORAGE_MB_PER_USER` | Total size of a user's uploaded files | `5000` |

Rate limits and quotas are counted in the memory of the API process, so run one process, as the Docker setup does. More of them need a shared store such as Redis.

> **Never commit `.env` files or API keys.** `.env` is listed in `.gitignore`.

---

## 📚 Guides

- [Quickstart](./docs/quickstart.md) and [questions and answers](./docs/faq.md)
- [Dashboards, sharing, imports, metrics and privacy](./docs/features.md)
- [Providers](./docs/providers.md) and [local models](./docs/local-models.md)
- [Selling Pro with Razorpay](./docs/payments.md)
- [What is kept, for how long, and backups](./docs/data.md)
- [Monitoring](./docs/monitoring.md) and [releasing](./docs/releasing.md)
- [Security](./docs/security.md) and [performance](./docs/performance.md)

---

## 🔌 Supported Providers

| Provider | Notes |
|---|---|
| OpenAI | Structured outputs supported |
| Anthropic | Tool use supported |
| Google Gemini | Via LiteLLM |
| Mistral, Groq, OpenRouter | Via LiteLLM |
| Ollama / LM Studio / vLLM | Local; use the OpenAI-compatible base URL |
| Any OpenAI-compatible API | Set a custom base URL |

Model names and capabilities change often. Check your provider's current documentation.

---

## 🔐 Security Notes

- **Generated code is untrusted.** It only runs inside the sandbox, never in the API process.
- **Keys:** never logged, redacted from tracebacks, never embedded in generated code, never placed in URLs.
- **Uploads:** size/type validated, stored per user, deletable on request.
- **Data sent to models:** only the schema, profile statistics, and small samples, never the full dataset. Turn on **Privacy** for a dataset to hide personal data, or use local models for sensitive data. [Details and limits](./docs/features.md#hiding-personal-data).
- Found a vulnerability? Please open a private security advisory instead of a public issue.

---

## 🧪 Testing & Benchmarks

```bash
# Backend
cd backend && pytest

# Frontend
cd frontend && npm test

# End-to-end, in a browser: starts its own copy of the app, and needs no model key
cd frontend && npx playwright install chromium && npm run e2e

# Model benchmark (question → expected answer)
cd backend && python -m benchmarks.run --model <provider/model>
```

The benchmark suite scores each model on whether the **executed result** matches a known answer. It is how we tune prompts for small models. Results and what we learned are in [docs/benchmarks.md](./docs/benchmarks.md).

Run it from `backend/`. Repeat `--model` to compare models. API keys are read from `<PROVIDER>_API_KEY` environment variables (for example `OPENAI_API_KEY`), and Ollama needs none.

```bash
python -m benchmarks.run --model ollama/llama3.1:8b --output benchmarks/results/llama.json
python -m benchmarks.run --model openai/<model> --limit 5
```

The report shows accuracy (overall and per difficulty), SQL repair retries, median latency, tokens and estimated cost. `--suite hard` uses messy data and `--suite tables` joins, `--repeat 3` runs everything three times and shows the mean and the range. `--dataset`, `--difficulty` and `--limit` select questions, `--delay` spaces them out for rate-limited keys, and `--api-base` sets a custom server URL. `--profile plain` turns off the per-model tuning, `--set OPTION=VALUE` changes one option, and `--fallback` adds a backup model. Ambiguous questions pass only if the model asks for clarification. The Python analysis path is off during benchmarks, and hosted models are billed for every run.

---

## 🗺️ Roadmap

**Done**

- [x] Upload, profile, chat → SQL, charts, bring your own key
- [x] Checked SQL with a repair loop, and Python in a locked container
- [x] Insights, forecasts, statistical tests and data cleaning
- [x] Exports, dashboards and shareable links
- [x] Database connectors (PostgreSQL, MySQL) and Google Sheets
- [x] Metric definitions, and hiding personal data
- [x] Profiles for small models, and a benchmark of local and hosted models with repeated runs
- [x] Questions that join several datasets, and choices when a question is vague

**Next**

- [ ] `v1.0.0` and a public server
- [ ] Multi-user workspaces

Full details in [PLAN.md](./PLAN.md).

---

## 🤝 Contributing

Contributions are welcome. [CONTRIBUTING.md](./CONTRIBUTING.md) explains the setup, the checks and what a pull request needs.

Something broken, an idea, a question, or just an opinion? [Open an issue](https://github.com/Slok9931/OpenAnalyst/issues/new/choose) and pick a form. Security problems go in [a private report](./SECURITY.md).

---

## 🙏 Acknowledgements

Inspired by the open-source [AI-DATA-ANALYST](https://github.com/axisgras-hash/AI-DATA-ANALYST) Auto-EDA project. Built with FastAPI, React, Apache ECharts, DuckDB, and LiteLLM.
