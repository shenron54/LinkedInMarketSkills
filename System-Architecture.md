# LinkedIn Market Skills — System Architecture

This document describes the **current** architecture of the LinkedIn Market Skills backend: how HTTP clients, Temporal, Pydantic AI, Apify, Gemini, and PostgreSQL (or SQLite) fit together to fetch job postings, extract and normalize skills, synthesize a market report, and rank apply targets.

For day-to-day setup and commands, see [README.md](README.md).

---

## 1. Goals and scope

- **Market insight**: Given a job title and location (e.g. “AI Engineer” in “Hong Kong”), aggregate skills mentioned across many LinkedIn-style job descriptions and surface the most common ones with supporting examples.
- **Apply assistance**: Produce a ranked list of postings from the same run with short rationales (LLM-assisted scoring).
- **API-first**: External users integrate via **FastAPI**; there is no required browser UI in this repo.
- **Durable execution**: Long-running steps (Apify runs, batched LLM calls) run under **Temporal** so failures, restarts, and retries are handled by the workflow engine.
- **Structured AI**: **Pydantic AI** agents return **validated Pydantic models**; agent calls that must survive workflow replay are wrapped as **Temporal agents** via `TemporalAgent` and `PydanticAIWorkflow`.

Out of scope for this document: frontends, authentication/authorization, multi-tenant isolation, and production hardening (secrets management, rate limits, observability stacks).

---

## 2. High-level system diagram

```mermaid
flowchart LR
  subgraph clients [Clients]
    HTTP[HTTP clients]
  end

  subgraph api [API process]
    FastAPI[FastAPI app]
  end

  subgraph temporal [Temporal cluster]
    W[MarketSkillsWorkflow]
  end

  subgraph worker [Worker process]
    Act[Activities]
    PAI[PydanticAIPlugin]
  end

  subgraph data [Persistence]
    DB[(SQLModel / DB)]
  end

  subgraph external [External services]
    Apify[Apify actor]
    Gemini[Google Gemini]
  end

  HTTP --> FastAPI
  FastAPI --> DB
  FastAPI --> temporal
  W --> Act
  W --> Gemini
  Act --> DB
  Act --> Apify
  PAI --> Gemini
  worker --> temporal
```

**Processes you typically run locally:**

| Process | Role |
|--------|------|
| **PostgreSQL** (or SQLite) | Stores runs, job rows, reports, apply leads |
| **`temporal server start-dev`** | Temporal dev server (default `localhost:7233`) |
| **`linkedin-market-api`** (or `uvicorn … api:app`) | HTTP API; starts workflows and reads DB |
| **`linkedin-market-worker`** | Executes `MarketSkillsWorkflow`, activities, and LLM steps registered with `PydanticAIPlugin` |

Optional: **`linkedin-market-schedules`** registers a cron-driven Temporal **Schedule** that starts the same workflow with configured default search parameters.

---

## 3. Repository layout (logical)

| Area | Path | Responsibility |
|------|------|----------------|
| HTTP API | `src/linkedin_market_skills/api.py` | Health, create run, read reports and apply lists |
| Settings | `src/linkedin_market_skills/config.py` | `pydantic-settings` `Settings`, LLM env sync |
| Domain models | `src/linkedin_market_skills/models.py` | API/workflow/agent DTOs (Pydantic v2) |
| ORM | `src/linkedin_market_skills/db.py` | SQLModel tables, engine, `init_db`, sessions |
| Job source | `src/linkedin_market_skills/sources/` | `JobSource` protocol; Apify implementation |
| Activities | `src/linkedin_market_skills/activities/market.py` | Side effects: DB, Apify |
| Workflow | `src/linkedin_market_skills/workflows/market_skills.py` | Orchestration, aggregation, agent calls |
| Agents | `src/linkedin_market_skills/agents/bundle.py` | Pydantic AI `Agent` + `TemporalAgent` wrappers |
| Worker | `src/linkedin_market_skills/worker.py` | Registers workflow, activities, plugin |
| Temporal client | `src/linkedin_market_skills/temporal_client.py` | Cached `Client.connect` for the API |
| Schedules | `src/linkedin_market_skills/schedules.py` | Daily schedule registration |
| CLI | `src/linkedin_market_skills/cli.py` | Console entrypoints |

---

## 4. Configuration and environment

`Settings` in `config.py` loads from environment variables (and optional `.env`). Important fields:

- **`DATABASE_URL`**: SQLAlchemy URL; defaults to SQLite for quick starts; Postgres is recommended for real use (`postgresql+psycopg://…`).
- **`APIFY_API_TOKEN`**, **`APIFY_ACTOR_ID`**: Apify credentials and actor id (default actor: `fantastic-jobs/advanced-linkedin-job-search-api`).
- **`GEMINI_API_KEY`**, **`LLM_MODEL`**: Gemini via pydantic-ai’s `google-gla` provider (default model `google-gla:gemini-2.5-flash`).
- **`TEMPORAL_HOST`**, **`TEMPORAL_NAMESPACE`**, **`TEMPORAL_TASK_QUEUE`**: Worker/API must agree on **task queue** name.
- **Daily schedule defaults** (`DAILY_*`): Used only by `linkedin-market-schedules`.

`sync_llm_env_from_settings()` copies `LLM_MODEL` and (when set) `GEMINI_API_KEY` into `os.environ` so imported agent modules resolve the model consistently. The implementation **does not** set `GOOGLE_API_KEY` when syncing Gemini settings, to avoid duplicate-key warnings from `google-genai`.

`agents/bundle.py` sets a **placeholder** `GEMINI_API_KEY` at import time if none is present so tests and API imports do not crash; the **worker** must run with a real key for LLM steps to succeed.

See [.env.example](.env.example) for a full template.

---

## 5. Persistence model

SQLModel tables in `db.py`:

- **`market_run`**: One logical “run” of the pipeline (query parameters, `status`, `temporal_workflow_id`, `error_message`, timestamps). Status values used in code: `pending`, `running`, `completed`, `failed`.
- **`job_posting`**: Normalized job rows for a run (`title`, `organization`, `url`, description text, Apify/`ai_*` enrichment fields, `extracted_skills` after LLM extraction).
- **`market_report`**: Final `MarketSkillsReport` JSON blob linked to a run.
- **`apply_lead`**: Ranked apply suggestions (score, rationale, FK to job posting). Replaced per run in `save_apply_leads` (delete then insert).

`init_db()` uses `SQLModel.metadata.create_all` at API startup and worker startup. Alembic is present for migrations if you evolve the schema beyond autogenerated tables.

---

## 6. Data acquisition: Apify source

The concrete integration is **`fetch_linkedin_jobs_via_apify`** in `sources/apify_linkedin.py`:

- Builds actor `run_input` with **`titleSearch` and `locationSearch` as lists** (actor schema requirement), plus `maxItems`, `timeRange`, `includeAi`, `descriptionType: "text"`.
- Calls `ApifyClient.actor(...).call(run_input=...)`, then iterates the default dataset into `list[dict]`.
- **`map_apify_item_to_job_fields`** maps raw items into fields stored on `JobPosting`, including optional AI-enriched columns (`ai_key_skills`, `ai_work_arrangement`, etc.).

`activities/market.py` wraps fetch errors in Temporal **`ApplicationError`**. Errors whose message contains **`Input is not valid`** are marked **`non_retryable=True`** so Temporal does not spin on bad actor input. Missing `APIFY_API_TOKEN` raises a non-retryable `ConfigError`-typed `ApplicationError` via a `ValueError` bridge.

The **`JobSource` protocol** in `sources/base.py` documents the intended extension point for non-Apify providers; only Apify is implemented today.

---

## 7. HTTP API

Defined in `api.py` (FastAPI, lifespan initializes DB).

| Method | Path | Behavior |
|--------|------|----------|
| `GET` | `/health` | Liveness |
| `POST` | `/market-runs` | Creates `MarketRun`, starts `MarketSkillsWorkflow` with id `market-skills-{uuid}`, stores workflow id on the row |
| `GET` | `/market-runs/{run_id}` | Run metadata |
| `GET` | `/reports/latest` | Latest `MarketReport` by `created_at` |
| `GET` | `/reports/{report_id}` | Specific report |
| `GET` | `/apply-list/latest` | Apply leads for the **most recently created** `MarketRun` (not necessarily the latest completed run) |

Request body for `POST /market-runs` is **`MarketRunCreate`**: `title_search`, `location_search`, `max_jobs` (10–5000), `time_range` (Apify values such as `1h`, `24h`, `7d`, `6m`), `include_ai`.

A **`422 Unprocessable Entity`** on `POST /market-runs` indicates validation failure (e.g. `max_jobs` below 10 or above 5000, or malformed JSON).

---

## 8. Temporal workflow: `MarketSkillsWorkflow`

Class: `MarketSkillsWorkflow` in `workflows/market_skills.py`, subclassing **`PydanticAIWorkflow`**.

**Registered Temporal agents** (`__pydantic_ai_agents__`):

- `temporal_skill_extraction_batch`
- `temporal_skill_normalize`
- `temporal_market_report`
- `temporal_apply_ranker`

These mirror the `TemporalAgent(...)` instances in `agents/bundle.py`.

### 8.1 Control flow (happy path)

1. **Resolve run id**: If `MarketWorkflowInput.market_run_id` is missing (e.g. schedule), **`create_market_run_activity`** inserts a new `MarketRun` and returns its id string. When started from the API, the id is already set.
2. **`record_temporal_workflow_id`**: Persists the Temporal workflow id on the run (note: API also sets `temporal_workflow_id` when starting the workflow).
3. **`mark_run_status(..., "running")`**.
4. **`fetch_jobs_activity`**: Apify fetch → raw dicts.
5. **`upsert_job_postings`**: Dedupes by `(linkedin_id, url, title)` within the run; inserts new `JobPosting` rows; returns insert count.
6. **Empty result shortcut**: If no rows inserted, writes a minimal `MarketSkillsReport`, marks `completed`, returns.
7. **Batched skill extraction** (batch size `_BATCH = 5`):
   - **`get_extraction_batch`**: Loads job excerpts (description truncated to 4000 chars + `ai_key_skills` hints).
   - **`temporal_skill_extraction_batch.run(...)`**: LLM → `BatchSkillExtraction`.
   - **`persist_extraction_batch`**: Writes `extracted_skills` per `JobPosting`.
   - Workflow **deterministically** aggregates raw skill strings into counts and example job titles (in-memory in the workflow).
8. **Normalization**: Top 200 raw skills by count are JSON-serialized; **`temporal_skill_normalize`** returns `SkillNormalizationResult` with canonical names and `merged_from`. Workflow merges counts/examples onto canonical keys and carries forward unmerged raw keys.
9. **Report synthesis**: Top 40 canonical skills by count are JSON-serialized; **`temporal_market_report`** returns **`MarketSkillsReport`** (`executive_summary`, `top_skills`, `methodology_note`).
10. **Apply ranking**: **`build_apply_context`** builds JSON of `ApplyJobSnapshot` rows; **`temporal_apply_ranker`** returns **`ApplyListResult`**.
11. **`save_market_report`**, **`save_apply_leads`**, **`mark_run_status(..., "completed")`**.

### 8.2 Failure handling

- **`ActivityError`**: Workflow marks the run **`failed`** with the activity error string, then re-raises.
- **Other exceptions**: Same pattern with `repr(e)`.

This keeps DB status aligned with workflow outcome when failures occur inside the `try` block.

### 8.3 Durable LLM execution

`PydanticAIWorkflow` + `TemporalAgent` ensure agent steps participate in Temporal’s durable execution model (checkpointing/replay semantics as provided by pydantic-ai’s Temporal integration). The worker registers **`PydanticAIPlugin()`** alongside the workflow.

---

## 9. Pydantic AI agents

All agents use **`retries=0`** at the Agent level; Temporal owns retry policies for activities where applicable.

| Agent name | Output type | Role |
|------------|-------------|------|
| `skill-extraction-batch` | `BatchSkillExtraction` | Per-job skill phrases from excerpts + hints |
| `skill-normalization` | `SkillNormalizationResult` | Canonical skill names, merge synonyms |
| `market-report` | `MarketSkillsReport` | Narrative + structured top skills from **provided** counts/examples only |
| `apply-ranker` | `ApplyListResult` | Ordered leads with scores 0–10 and rationales |

Instructions in `bundle.py` emphasize **no fabrication** of URLs, employers, or postings for report and ranking agents.

---

## 10. Schedules

`schedules.py` creates a Temporal **Schedule** with:

- **Cron** from `DAILY_MARKET_CRON` (default `0 8 * * *`).
- **Action**: start `MarketSkillsWorkflow.run` with `MarketWorkflowInput` built from `DAILY_*` settings, `market_run_id=None` so the workflow creates the run row inside Temporal.
- **Overlap policy**: `SKIP` (skip if previous run still active).

**Operational note:** Ensure the schedule’s workflow id strategy matches your retention and idempotency expectations if you run this in production (dev registration is primarily for learning/local automation).

---

## 11. CLI entrypoints

From `pyproject.toml` `[project.scripts]`:

- **`linkedin-market-api`**: Runs Uvicorn on `API_HOST` / `API_PORT`.
- **`linkedin-market-worker`**: Connects to Temporal; on connection failure, surfaces a clear message to run `temporal server start-dev` or fix `TEMPORAL_HOST`.
- **`linkedin-market-schedules`**: Registers the daily schedule (`--schedule-id` optional).

---

## 12. Testing

Tests live under `tests/` (API, Apify mapper, config). They use mocks and fixtures (`conftest.py`) so CI does not require Apify, Gemini, or Temporal.

---

## 13. Design choices and trade-offs

- **Third-party jobs API vs scraping**: LinkedIn’s terms and fragility of HTML scraping favor **Apify/Fantastic.jobs** for acquisition; the app stays a consumer of structured JSON.
- **Workflow vs fat activities**: Apify and DB writes are **activities**; LLM structure is **agents**; aggregation that must be cheap and deterministic stays **in the workflow** (plain Python), minimizing LLM spend and keeping counts reproducible given fixed extraction outputs.
- **Batch size 5**: Balances payload size, Gemini latency, and Temporal history size; tune `_BATCH` if needed.
- **`/apply-list/latest` semantics**: Tied to the latest **created** run, not latest **completed** run — callers should verify `market_run.status` via `GET /market-runs/{id}` if they need consistency.

---

## 14. Extension directions (not yet implemented)

- Additional **`JobSource`** implementations (other APIs) behind the same activity boundary.
- Stronger **idempotency** keys for workflow starts and schedule workflow ids.
- **Authn/z** on the API, per-tenant namespaces, and pagination on reports/leads.
- **Observability**: structured logging, metrics, and tracing around Apify and Gemini calls.

---

*Document version: matches codebase as of the MVP described above; update this file when workflows, API routes, or persistence change materially.*
