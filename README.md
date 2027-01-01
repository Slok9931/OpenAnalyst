# 🧠 OpenAnalyst

**An open-source, bring-your-own-key AI Data Analyst. Upload a dataset, ask questions in plain English, and get verified answers, charts, and reproducible code, using any LLM provider you choose, including fully local models.**

[![CI](https://github.com/Slok9931/OpenAnalyst/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Slok9931/OpenAnalyst/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Slok9931/OpenAnalyst)](https://github.com/Slok9931/OpenAnalyst/releases/latest)
[![License: MIT](https://img.shields.io/github/license/Slok9931/OpenAnalyst)](./LICENSE)

**[Get started](#-getting-started)** · **[Contribute in 5 steps](#-contributing)** · **[Good first issues](https://github.com/Slok9931/OpenAnalyst/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22)** · **[Guides](#-guides)**

> **Status:** `v1.1.0` is the latest release. It works from upload to dashboard, and it still gets things wrong: see [how good the answers are](#how-good-are-the-answers). *OpenAnalyst* signals "open": open source, and open to any model provider.

![The demo: asking which region brings in the most revenue, the answer with its chart, and a dashboard](docs/images/demo.gif)

---

## ✨ Why OpenAnalyst?

Most "chat with your data" tools lock you into one model, hide how answers were produced, and send your data to a third party. OpenAnalyst is built around three ideas:

1. **Any model, your key.** OpenAI, Anthropic, Google Gemini, Mistral, Groq, OpenRouter, or local models through Ollama / any OpenAI-compatible endpoint.
2. **Trust through transparency.** Every answer shows the SQL/code that produced it. Numbers are computed by code, never by the LLM.
3. **Works well with small models.** Structured outputs, schema-aware prompting, validation, and a self-repair loop so that cheap and local models give reliable results.

### How good are the answers?

Measured on questions with known answers. Each score is the mean of two or three runs. The first four models run on your own computer.

| Model | Tidy data | Messy data | Untidy values | Joins | Asks when a question is vague |
|---|---|---|---|---|---|
| `qwen2.5-coder:1.5b` | 74% | 24% | 22% | 45% | 22 of 22 |
| `qwen2.5-coder:3b` | 80% | 60% | 67% | 45% | 22 of 22 |
| `qwen2.5-coder:7b` | 81% | 62% | 92% | 79% | 22 of 22 |
| `llama3.1:8b` | 76% | 62% | 81% | 55% | 22 of 22 |
| `gpt-oss-20b` (hosted) | – | 88% | 100% | – | 12 of 12 |
| `gpt-oss-120b` (hosted) | – | 88% | 100% | – | 12 of 12 |
| `qwen3.8-27b` (hosted) | – | 96% | 100% | – | 12 of 12 |

The app tells models how to clean values. That advice raised the scores on untidy values from 0–42% to the ones shown, except for the smallest model.

Before the app looked for vague questions itself, three of the four local models asked about none of them. Where the answers fail and how it is measured: [benchmarks](./docs/benchmarks.md).

---

## 🚀 Features

### Core
- 📁 Upload CSV, TSV, Excel, JSON, JSON Lines (`.jsonl`, `.ndjson`), and Parquet files; each upload is converted to a typed Parquet dataset with DuckDB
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
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
cp .env.example .env               # the defaults work on your computer
alembic upgrade head                # create/update the application tables
uvicorn app.main:app --reload --port 8000
```
API docs: http://localhost:8000/docs

### 3. Frontend
In a second terminal, from the `OpenAnalyst` folder:
```bash
cd frontend
npm install
cp .env.example .env               # already points to the backend above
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

## 🤝 Contributing

You need no API key, and your first pull request can be small.

1. **Pick an issue.** The [good first issues](https://github.com/Slok9931/OpenAnalyst/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22) name the files to change and how to test. Leave a comment, so that two people don't do the same work.
2. **Fork and branch from `dev`**, not from `main`. The [exact commands](./CONTRIBUTING.md#get-the-code) are in the contribution guide.
3. **Set it up** with the steps above.
4. **Make the change**, with a test that fails without it, and [run the checks](./CONTRIBUTING.md#check-your-change).
5. **Open a pull request against `dev`.**

Something broken, an idea, a question, or just an opinion? [Open an issue](https://github.com/Slok9931/OpenAnalyst/issues/new/choose) and pick a form. Security problems go in [a private report](./SECURITY.md).

---

## ⚙️ Configuration

The defaults work on your own computer. Settings live in `backend/.env`, copied from `.env.example`.

- [All settings](./docs/configuration.md): database, limits, key storage, demo, payments
- [Using the API](./docs/api.md): signing in, testing a model, usage and costs. The full list of routes is at http://localhost:8000/docs while the backend runs

> **Never commit `.env` files or API keys.** `.env` is listed in `.gitignore`.

---

## 📚 Guides

- [Quickstart](./docs/quickstart.md) and [questions and answers](./docs/faq.md)
- [Dashboards, sharing, imports, metrics and privacy](./docs/features.md)
- [Settings](./docs/configuration.md) and [the API](./docs/api.md)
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
cd frontend && npm run lint && npm test -- --run

# End-to-end, in a browser: starts its own copy of the app, and needs no model key
cd frontend && npx playwright install chromium && npm run e2e

# Model benchmark (question → expected answer)
cd backend && python -m benchmarks.run --model <provider/model>
```

The benchmark suite scores each model on whether the **executed result** matches a known answer. It is how we tune prompts for small models. Results, what we learned and every option are in [docs/benchmarks.md](./docs/benchmarks.md).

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

- [x] `v1.0.0`, the first release
- [x] `v1.1.0`, with fixes and features from contributors

**Next**

- [ ] A public server
- [ ] Multi-user workspaces

Full details in [PLAN.md](./PLAN.md).

---

## 🙏 Acknowledgements

Inspired by the open-source [AI-DATA-ANALYST](https://github.com/axisgras-hash/AI-DATA-ANALYST) Auto-EDA project. Built with FastAPI, React, Apache ECharts, DuckDB, and LiteLLM.
