# 📋 OpenAnalyst: Project Plan

A phased, step-by-step plan to build a **bring-your-own-key AI Data Analyst platform** with a React + ECharts frontend and a Python + FastAPI backend.

**How to use this file:** work top to bottom. Each phase has a goal, tasks, and a "done when" checklist. Don't start a phase until the previous one's exit criteria are met. Time estimates assume roughly 10–15 hours/week for one developer, so adjust to your pace.

**Total estimate:** about 16–20 weeks to a polished v1. The usable MVP is at the end of Phase 5 (about week 9).

---

## 🎯 Guiding Principles

1. **The LLM never does math.** Code (SQL/Python) computes every number; the model plans and narrates.
2. **Transparency first.** Every answer exposes its SQL/code.
3. **Shrink the problem for the model.** Schema-aware context, constrained outputs, validation, repair loops.
4. **Security by default.** Generated code is untrusted; keys are secrets.
5. **Measure, don't guess.** A benchmark suite decides which prompt/model changes actually help.
6. **Ship vertical slices.** Get a thin end-to-end flow working early, then deepen it.

---

## 🧭 Phase Overview

| # | Phase | Outcome | Est. |
|---|---|---|---|
| 0 | Foundations & decisions | Repo, tooling, key decisions made | 1 wk |
| 1 | Backend skeleton | FastAPI app, DB, auth, config | 1–2 wks |
| 2 | Data layer | Upload, DuckDB, profiling | 2 wks |
| 3 | LLM provider layer (BYOK) | Any provider via one interface | 1–2 wks |
| 4 | Frontend skeleton | React app, upload, data views | 2 wks |
| 5 | Chat → SQL → answer (MVP) | End-to-end Q&A with ECharts | 2–3 wks |
| 6 | Sandbox & reliability | Safe execution, repair loop | 2 wks |
| 7 | Small-model optimization | Benchmarks, structured outputs | 2 wks |
| 8 | Product features | Export, dashboards, compare models | 2–3 wks |
| 9 | Hardening & testing | Security, perf, E2E tests | 1–2 wks |
| 10 | Deploy & launch | Docker, CI/CD, docs, release | 1 wk |
| 11 | Pro plan & payments | Optional Free and Pro plans, sold through Razorpay | 1 wk |
| 12 | Answer quality & reach | Vague questions, messy data, several tables, safer sessions | 2 wks |

---

## Phase 0: Foundations & Decisions (Week 1)

**Goal:** remove ambiguity before writing real code.

### Tasks
- [x] Finalize the name as **OpenAnalyst**. Availability checks for domain, GitHub org, and package registries remain to be completed before a public launch.
- [x] Create a monorepo: `backend/`, `frontend/`, `sample_data/`, `docs/`
- [x] Add `README.md`, `PLAN.md`, `LICENSE`, `.gitignore` (include `.env`), `.env.example`
- [x] Set up tooling:
  - Backend: `uv` or `pip` + `pyproject.toml`, `ruff`, `black`, `mypy`, `pytest`, `pre-commit`
  - Frontend: Vite + React + TypeScript, ESLint, Prettier, Vitest (now Next.js)
- [x] Set up GitHub Actions: lint + test/build checks on every PR (workflow added; first hosted run pending)
- [x] **Decide and write down (ADR files in `docs/decisions/`):**
  - Key storage: *browser-only per-request* vs *server-side encrypted* (recommended: support both, default to browser)
  - Sandbox approach: Docker+gVisor vs E2B vs Pyodide (recommended for v1: Docker with strict limits, with a restricted DuckDB-SQL-only path as the default)
  - Database: Postgres (SQLite for local dev)
  - Analysis strategy: **text-to-SQL on DuckDB first**, Python only for things SQL can't do
- [x] Add 3–4 sample datasets (sales, ratings, synthetic HR, time series) for demos and tests

### Done when
- [x] CI is green on an empty skeleton
- [x] All key decisions are written down

---

## Phase 1: Backend Skeleton (Weeks 2–3)

**Goal:** a running FastAPI service with config, DB, and auth.

### Tasks
- [x] FastAPI app factory, versioned routes (`/api/v1`), health check
- [x] Settings via Pydantic Settings (`.env`)
- [x] Structured logging with **automatic secret redaction** (keys, tokens, auth headers)
- [x] SQLAlchemy models + Alembic migrations: `User`, `Dataset`, `Conversation`, `Message`, `ProviderConfig`
- [x] Auth: email/password with bcrypt-hashed passwords + JWT access/refresh tokens. OAuth is deferred.
- [x] CORS, rate limiting, request-size limits
- [x] Global error handling with consistent error JSON
- [x] Tests: auth flow, health, config loading, API protections, errors, and log redaction

### Done when
- [x] You can register, log in, and call a protected endpoint
- [x] Logs redact secrets from messages, structured fields, and exception traces (verified by tests)

---

## Phase 2: Data Layer (Weeks 4–5)

**Goal:** upload files and understand them automatically.

### Tasks
- [x] Upload endpoint: CSV, XLSX/XLS, JSON, Parquet; validate type and size; stream to storage
- [x] Robust CSV loading: encoding detection, delimiter sniffing, header detection (reuse the multi-encoding idea from the original notebook)
- [x] Convert each upload into a **DuckDB table / Parquet file**, one per dataset
- [x] **Profiler** that returns, per column: dtype, null %, distinct count, min/max/mean/std, top values, sample values, inferred semantic type (id, date, category, currency, free text)
- [x] Dataset-level checks: row/column counts, duplicate rows, constant columns, high-cardinality columns, outlier flags (IQR), mixed-type columns
- [x] **Schema summary builder**: compact text/JSON used later in prompts (capped length; truncate wide tables smartly)
- [x] Column descriptions: let users add descriptions and metric definitions (stored in DB)
- [x] Endpoints: list/get/delete datasets, preview rows (paginated), get profile
- [x] Tests with messy files (bad encoding, merged headers, empty columns, huge file)

### Done when
- [x] Uploading the sample datasets produces a correct profile in under a few seconds
- [x] A 100 MB+ file loads without crashing the API

---

## Phase 3: LLM Provider Layer, BYOK (Weeks 6–7)

**Goal:** one internal interface that works with any provider.

### Tasks
- [x] Integrate **LiteLLM**; wrap it in your own `LLMClient` interface (`complete`, `complete_structured`, `stream`) so you can swap the library later
- [x] Provider registry: OpenAI, Anthropic, Gemini, Mistral, Groq, OpenRouter, Ollama, custom OpenAI-compatible base URL
- [x] Per-request key passing (browser mode) **and** encrypted server storage (server mode, using envelope encryption, never plain text in DB)
- [x] `POST /providers/test`: makes a tiny call; returns friendly errors (invalid key, no quota, model not found, timeout, network)
- [x] Capability flags per model: supports JSON schema output? tool calling? streaming? context window?
- [x] Token counting and **cost tracking** per call (store prompt/completion tokens and estimated cost)
- [x] Retry with backoff for rate limits; request timeouts; cancellation
- [x] Tests with mocked providers; one opt-in live test per provider

### Done when
- [x] Switching providers requires no code change, only config
- [x] A bad key produces a clear message, and the key never appears in logs or responses

---

## Phase 4: Frontend Skeleton (Weeks 7–8)

**Goal:** a usable shell with auth, upload, and data exploration. (Can overlap with Phase 3.)

### Tasks
- [x] Project setup: React + TypeScript + Vite, Tailwind, React Router (now Next.js)
- [x] State: TanStack Query for server data, Zustand for UI state
- [x] Typed API client (generate from FastAPI's OpenAPI schema)
- [x] Pages: Login/Register, Datasets, Dataset Detail, Chat, Settings
- [x] Drag-and-drop upload with progress and error states
- [x] Data table with pagination (virtualized for large previews)
- [x] **Profile view using ECharts:** missing-value bar chart, histograms, category bar charts, correlation heatmap
- [x] **Provider settings UI:** add key, choose model, test connection, show status; clear explanation of where the key is stored
- [x] Layout: sidebar (datasets/conversations), responsive design, dark mode
- [x] Component tests (Vitest + Testing Library)

### Done when
- [x] A user can sign up, upload a file, see its profile and charts, and save a provider key

---

## Phase 5: Chat → SQL → Answer, the MVP (Weeks 9–11)

**Goal:** the first end-to-end "ask a question, get a trustworthy answer" flow.

### Tasks
- [x] Prompt v1: system prompt + schema summary + user question → **DuckDB SQL**
- [x] **SQL validation** with `sqlglot`: parse, allow only `SELECT`, verify tables/columns exist, add a row limit
- [x] Execute against DuckDB in read-only mode with a timeout
- [x] **Result → visualization:** deterministic rules choose a chart type from the result shape (1 category + 1 number → bar; date + number → line; 2 numbers → scatter; 1 number → KPI card) and build an **ECharts option JSON** on the backend
- [x] Explanation step: the LLM receives the question + SQL + *the actual result rows* and writes a short plain-English answer (it must only reference numbers present in the result)
- [x] Streaming responses (SSE): stages "Planning → Writing SQL → Running → Explaining"
- [x] Conversation memory: pass the last N turns + previous SQL for follow-ups
- [x] Chat UI: message list, code panel (SQL with copy/edit/re-run), result table, ECharts chart, token/cost badge, error states
- [x] "Chart editing by chat" (change chart type, top N, colors) via a small chart-spec modifier
- [x] Save conversations and messages

### Done when ✅ **MVP**
- [x] On the sample datasets, a user can ask 10 varied questions and get correct SQL, a result, a chart, and an explanation
- [x] Every answer shows its SQL, and users can edit and re-run it

---

## Phase 6: Sandbox & Reliability (Weeks 12–13)

**Goal:** make failures recoverable and execution safe.

### Tasks
- [x] **Repair loop:** on SQL error or empty/suspicious result, send the error + previous attempt back; max 2–3 retries; record each attempt for debugging
- [x] Pre-execution checks: column-name fuzzy matching ("Did you mean `avg_rating`?"), type compatibility
- [x] Python analysis path (for stats, forecasting, custom plots) **only** inside the sandbox:
  - No network access, no filesystem access beyond a scratch dir
  - CPU, memory, and wall-time limits; output size limits
  - Allow-list of libraries (pandas, numpy, scipy, statsmodels, scikit-learn)
  - Returns structured output (tables, ECharts options, text), not arbitrary files
- [x] Router agent: decides SQL vs Python vs "needs clarification"
- [x] Clarifying questions for ambiguous requests ("revenue by what period?")
- [x] Guardrails: refuse destructive operations, detect prompt injection in data values (cell contents are *data*, never instructions)
- [x] Observability: per-request trace (prompts, attempts, timings, token counts), with secrets redacted
- [x] Tests, including **adversarial ones**: malicious SQL, `os.system` attempts, infinite loops, memory bombs, prompt injection in a CSV cell

### Done when
- [x] Adversarial test suite passes, and sandbox escapes are impossible by design
- [x] The repair loop fixes a clear majority of first-attempt failures (track the rate)

---

## Phase 7: Small-Model Optimization (Weeks 14–15)

**Goal:** make cheap and local models genuinely usable. This is your differentiator.

### Tasks
- [x] **Build the benchmark first:** 50–100 questions across 4–5 sample datasets, each with a verified expected result (and difficulty tags: simple filter, aggregation, join, time series, window function, ambiguous)
- [x] Benchmark runner: executes the pipeline per model, compares **executed results** (not SQL text), reports accuracy, retry count, latency, and cost
- [x] Record a **baseline** for 3–4 models (e.g., one large hosted, one small hosted, one local 7–8B). Recorded for four local models (1.5B–8B); hosted models still need an API key
- [x] Improve one thing at a time and re-run the benchmark:
  - [x] Better schema context: sample values, enum lists for low-cardinality columns, user descriptions, relevant-column selection for wide tables
  - [x] **Dynamic few-shot:** retrieve similar question → SQL examples from a curated library
  - [x] **Constrained output:** JSON-schema / grammar-constrained decoding for local models; tool-calling for API models
  - [x] **Query-spec mode:** model emits a JSON spec (`select`, `filters`, `group_by`, `agg`, `order`, `limit`) that your code compiles to SQL, which is the most reliable option for very small models
  - [x] Task decomposition: router → planner → generator → explainer with short, focused prompts
  - [x] Self-consistency: sample multiple candidates, execute, majority-vote on results (use for hard questions)
  - [x] **Tiered fallback:** small model first, escalate to a larger one if validation fails or confidence is low
  - [x] Lower temperature, explicit "use only these columns" rules
- [x] Per-model profiles: automatically choose strategy (spec mode vs SQL mode) from its size and provider (spec mode is available but off, because it lowered the score)
- [x] Publish benchmark results in `docs/benchmarks.md`

### Done when
- [x] A small/local model reaches an accuracy you consider acceptable on the benchmark, and you can show before/after numbers
- [x] Prompt changes can no longer ship without a benchmark run (add to CI as a scheduled job)

---

## Phase 8: Product Features (Weeks 16–18)

**Goal:** features that make people come back. Build in this order of impact.

### Trust & reproducibility
- [x] Export analysis as **`.ipynb`** and `.py` (with the SQL/code, results, and charts)
- [x] "Assumptions" panel: show what the model assumed (null handling, date ranges, filters)
- [x] Feedback buttons (👍/👎) with optional correction, which feeds the few-shot library with user consent

### Analysis depth
- [x] **One-click auto-insights** after upload: top findings, anomalies, trends, correlations
- [x] Data cleaning assistant: suggest fixes (fill/drop/impute, type fixes) that the user approves; keep a reversible cleaning log
- [x] Statistical test helper with plain-English explanations
- [x] Simple forecasting for time series

### Sharing & organization
- [x] Pin charts to **dashboards**; drag-to-arrange layout; save/load
- [x] Shareable read-only links (with expiry)
- [x] Export dashboards/reports to HTML and PDF

### BYOK differentiators
- [x] **Side-by-side model comparison** for one question (SQL, result, cost, latency)
- [x] Usage & cost dashboard per provider/model
- [x] **PII masking mode:** detect and mask emails, phones, names in samples sent to models
- [x] Local-first mode guide (Ollama setup wizard)

### Data sources
- [x] Connectors: PostgreSQL/MySQL (read-only), Google Sheets
- [x] **Semantic layer:** define metrics once ("revenue = price × quantity") and reuse them in prompts

### Done when
- [x] A new user can go from upload to a saved, shareable dashboard in under 10 minutes

---

## Phase 9: Hardening & Testing (Weeks 18–19)

### Tasks
- [x] Security review: OWASP top 10 checklist, dependency scanning (`pip-audit`, `npm audit`), secret scanning in CI
- [x] Penetration-style tests on upload, auth, sandbox, and share links
- [x] Per-user quotas and rate limits (uploads, queries, sandbox time)
- [x] Performance: profile slow endpoints, cache profiles and schema summaries, index metadata tables
- [x] Load test chat and upload endpoints
- [x] Accessibility pass (keyboard navigation, chart alt text/summary)
- [x] E2E tests (Playwright): signup → upload → add key → ask → export
- [x] Error-state polish: empty datasets, huge results, provider outages
- [x] Data lifecycle: delete-my-data option, retention policy, backups

### Done when
- [x] No critical or high findings remain open
- [x] E2E suite passes in CI

---

## Phase 10: Deploy & Launch (Week 20)

### Tasks
- [x] Production `docker-compose.yml` (API, Postgres, reverse proxy; the Python sandbox stays off on a public server)
- [x] Reverse proxy with HTTPS (Caddy); env-based config; secrets are generated on the server
- [x] CI/CD: build images, run tests, deploy on tag
- [ ] Hosting: a VPS or container platform; managed Postgres; object storage for files
- [x] Monitoring: error tracking, uptime checks, log aggregation (with redaction)
- [x] Documentation site: quickstart, provider setup guides, local-model guide, security model, FAQ
- [x] Demo video/GIF and a public **demo mode** using sample data (no key needed)
- [x] Release notes for `v1.0.0` (`docs/releases/v1.0.0.md`)
- [x] Launch: tag `v1.0.0` and share it (GitHub, relevant communities)
- [x] Set up issue templates, a contribution guide, and a feedback channel

### Done when
- [ ] A stranger can follow the README and be productive in 15 minutes

---

## Phase 11: Pro Plan & Payments (Week 21)

**Goal:** let a hosted copy pay for itself, while a self-hosted copy without payment keys stays free and unlimited.

### Tasks
- [x] Free and Pro limits enforced by the API: datasets, dashboards, file size, share links, model comparison, database import
- [x] Keep chat, SQL, insights, forecasts, cleaning and exports in both plans
- [x] Razorpay one-time payments for 30 or 365 days, with the price set on the server
- [x] Confirm the signature, amount and captured status before Pro starts, and add the days only once per payment
- [x] Webhook endpoint for payments and full refunds; find payments whose tab was closed
- [x] Plan page, checkout and upgrade prompts
- [x] Setup guide (`docs/payments.md`)
- [ ] Decide the final prices (₹499 and ₹4,999 are placeholders)
- [ ] Permanent web address, then a Razorpay webhook tested with a real refund
- [ ] Razorpay account approval and live keys
- [ ] Invoices, GST and emailed receipts
- [ ] Terms, privacy and refund policy pages

### Done when
- [x] A test-mode payment turns an account from Free to Pro
- [ ] A real payment works, and a refund removes Pro

---

## Phase 12: Answer Quality & Reach (Weeks 22–23)

**Goal:** close the gaps the benchmark and the security review name, and show each gain with numbers.

### Do first
- [x] Benchmark hosted models, cheap or free-tier ones, and repeat every run
  - [x] Repeat runs, report the mean and the range, and run hosted models from GitHub with a key stored as a secret
  - [x] Run them and publish the scores
- [x] Vague questions: notice them and ask what is meant before writing SQL, with a before-and-after score
- [x] Harder data: messy, unfamiliar datasets in the benchmark, with the failures sorted by cause

### Do next
- [x] Questions over several tables: choose up to three more datasets, checked join columns, and a benchmark with 14 join questions
- [x] Move the session out of local storage into an HTTP-only cookie
- [x] README: the real frontend stack, an accurate roadmap, and the benchmark table near the top
- [x] Untidy values: find stray spaces, mixed spellings and amounts stored as text, tell the model how to clean them, and show the gain on questions no prompt was tuned on
  - [x] Measure the hosted models on the older messy questions again

### Done when
- [x] Every number in the README comes from repeated runs
- [x] A question that joins two uploaded files gets a correct answer

---

## 🧱 API Surface (reference)

```
POST   /api/v1/auth/register | /login | /refresh
GET    /api/v1/datasets              POST /api/v1/datasets (upload)
GET    /api/v1/datasets/{id}         DELETE /api/v1/datasets/{id}
GET    /api/v1/datasets/{id}/preview | /profile
PATCH  /api/v1/datasets/{id}/columns (descriptions, metrics)
POST   /api/v1/providers/test
GET    /api/v1/models                (capabilities)
POST   /api/v1/chat                  (SSE stream)
GET    /api/v1/conversations | /{id}
POST   /api/v1/query/rerun           (edited SQL)
POST   /api/v1/export/notebook | /report
GET    /api/v1/dashboards | POST | PATCH
GET    /api/v1/billing               (plan, limits, prices, payments)
POST   /api/v1/billing/orders | /verify | /check
POST   /api/v1/billing/webhook       (called by Razorpay, checks its signature)
```

---

## 🧪 Testing Strategy

| Level | Tool | What it covers |
|---|---|---|
| Unit | pytest, Vitest | Profiler, SQL validator, chart builder, key redaction |
| Integration | pytest + test DB | Upload → profile, chat pipeline with mocked LLM |
| E2E | Playwright | Full user journeys |
| Security | Custom adversarial suite | Sandbox escapes, injection, key leakage |
| Model quality | Benchmark runner | Accuracy per model/prompt version |

---

## ⚠️ Risks & Mitigations

| Risk | Mitigation |
|---|---|
| Arbitrary code execution | Sandbox, SQL-first strategy, allow-listed libraries, no network |
| API key leakage | Redaction in logs, per-request mode default, encryption at rest, never in generated code |
| Hallucinated numbers | Code computes numbers; explainer sees only real results; show SQL always |
| Prompt injection via cell values | Treat data as data; never include raw cells as instructions; delimiter + warnings in prompts |
| Provider API changes | Own `LLMClient` interface over LiteLLM; mocked tests; pinned versions |
| Small models underperform | Benchmark-driven tuning, query-spec mode, few-shot, tiered fallback |
| Scope creep | Ship the MVP first (end of Phase 5); treat Phase 8 as a prioritized backlog |
| Forged or repeated payments | Signature check, amount confirmed with Razorpay, one status change per payment |
| Large-file performance | DuckDB/Parquet, profile caching, sampled previews |

---

## ✅ Definition of Done (per feature)

- [ ] Code reviewed, linted, and typed
- [ ] Unit/integration tests added; CI green
- [ ] Secrets/PII reviewed (no leaks in logs or responses)
- [ ] Docs updated (README, API docs, or guide)
- [ ] Benchmark run if prompts or model logic changed

---

## 📌 Suggested First Week Checklist

1. [ ] Create the repo and monorepo layout
2. [ ] Set up CI with lint + test
3. [ ] Write the ADRs (key storage, sandbox, DB, SQL-first)
4. [ ] Scaffold FastAPI with `/health` and Vite+React with a hello page
5. [ ] Load one sample CSV into DuckDB and print its profile from a script, a throwaway prototype that proves the core idea before the full build

> Start small, get one question answered end-to-end quickly, then widen. Reliability and transparency matter more than the number of features.
