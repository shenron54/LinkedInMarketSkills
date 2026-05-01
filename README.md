# LinkedIn Market Skills

API-first job market analysis: fetch LinkedIn-indexed postings via Apify (Fantastic.jobs), extract and normalize skills with **Pydantic AI**, and orchestrate durable runs with **Temporal**.

## Quick start

1. Copy `.env.example` to `.env` and set `DATABASE_URL`, `APIFY_API_TOKEN`, `GEMINI_API_KEY` (Google AI Studio key; required for real LLM calls on the worker), and Temporal address if not local.

2. Start Postgres: `docker compose up -d`

3. Start Temporal dev server **before** the worker: `temporal server start-dev` (install: `brew install temporal`). If you see `Connection refused` on port `7233`, the server is not running.

4. Install: `uv sync --extra dev` (add `--extra ui` if you use the Gradio browser UI below)

5. DB schema: tables are created on API/worker startup (`init_db`). For migrations, configure `DATABASE_URL` and use Alembic (`alembic upgrade head` after generating revisions).

6. Run API: `uv run uvicorn linkedin_market_skills.api:app --reload --host 0.0.0.0 --port 8000`

7. Run worker (separate terminal): `uv run linkedin-market-worker` — use a valid `GEMINI_API_KEY`. Optional: change `LLM_MODEL` (e.g. `google-gla:gemini-2.5-pro`).

8. Create a market run: `POST /market-runs` with JSON body (see OpenAPI at `/docs`).

**Note:** The agent module sets a placeholder `GEMINI_API_KEY` only so the API can import without secrets. The **worker** will fail LLM calls until a real key is set. If you set the key only in `.env` under `GEMINI_API_KEY=`, `load_dotenv()` and `sync_llm_env_from_settings()` ensure the Google client sees it.

## Endpoints

- `POST /market-runs` — start ingestion + analysis workflow
- `GET /market-runs` — recent runs (`limit` query param, default 20, max 100)
- `GET /market-runs/{id}` — run status
- `GET /market-runs/{id}/report` — skills report for that run (404 if not written yet)
- `GET /market-runs/{id}/apply-list` — ranked apply list for that run
- `GET /reports/latest` — latest skills report by report `created_at`
- `GET /reports/{id}` — report by id
- `GET /apply-list/latest` — ranked apply list for the **most recently created** market run (may not match `/reports/latest`; prefer run-scoped routes above for a consistent view)

## Gradio UI

Optional browser UI that calls the HTTP API over the network (no direct DB access).

1. Install: `uv sync --extra dev --extra ui`
2. Set `API_BASE_URL` in `.env` (see `.env.example`) to match the API (default `http://127.0.0.1:8000`). Optionally set `GRADIO_SERVER_NAME` and `GRADIO_SERVER_PORT` (defaults `0.0.0.0` / `7860`).
3. Start the API (and worker if you start new runs from the UI): same as quick start steps 6–7.
4. Run: `uv run linkedin-market-ui` and open the printed local URL.

Tabs cover health checks, listing runs, run detail (with optional polling while a run is pending or running), starting a new run, viewing reports (per run or global latest), and apply targets with clickable links.

## Daily schedule

After Temporal is up: `uv run linkedin-market-schedules --schedule-id linkedin-market-daily`  
Tune defaults via `DAILY_*` env vars in `.env.example`. Re-running create may fail if the schedule id already exists.

## Scripts

- `linkedin-market-api` – same as uvicorn entry (optional)
- `linkedin-market-worker` – Temporal worker
- `linkedin-market-schedules` – register daily schedule (see `--help`)
- `linkedin-market-ui` – Gradio UI (`--extra ui`); requires a running API at `API_BASE_URL`

## License

MIT (adjust as needed).
