# PonnoStack Agent (`v1.1.6`)

Modular FastAPI AI Agent platform supervised by `C:\Core-VPS` (`Core_VPS_Sentinel`, Port `5060`), with LangChain multi-LLM fallback (`gemini-3.5-flash-lite` → `groq` → `openrouter`), SQLite WAL state (`data/ponnostack_agent.db`), APScheduler + serial single-queue worker, Lead Department (`lead_dept`) for Bangladesh Facebook Page (No-Website) discovery across Meta Ad Library, Facebook Search, and Google Maps, and live telemetry bridge to `ponnostack_backend`.

## Endpoints (`127.0.0.1:5060`)
- `GET /health` — Service status, version, uptime, `ai_status`, discovered `departments`
- `GET /ai/test` — Live Gemini API connectivity smoke test
- `POST /leads/hunt`, `POST /leads/stop`, `GET /leads/status` — 5-keyword 3-source lead hunting & live status

## Release Log
- **`v1.1.6`**: Set default `HuntRequest.limit` to `20`.
- **`v1.1.5`**: Suppress late `_sync_progress_remote` calls once `_stop_event` is set so stopped hunts never re-emit hunting/finished logs.
- **`v1.1.4`**: Gemini `research_bd_keywords` now returns tagged keywords (`meta_ads`, `fb_search`, `google_maps`) for filterable review & import in `#keywords`.
- **`v1.1.3`**: Clean `IDLE` reset on remote Stop/Delete without re-syncing cleared batch.
- **`v1.1.2`**: Cross-run deduplication via `/api/leads/known-urls` + dynamic 8-city & shuffled modifier rotation + 5-scroll Meta Ad Library discovery so repeated keywords always find fresh unique sellers.
- **`v1.1.1`**: Immediate remote `STOPPED` signal handling + timeline confirmation (`poll_remote_jobs`), 3-round (`Dhaka`/`Chattogram`/`Sylhet`) 50-lead production loop, and live ETA metrics.
- **`v1.1.0`**: Added Lead Department (`departments/lead_dept.py`, `ai/prompts/lead_qualify.py`, `controllers/lead_controller.py`, `routes/lead_route.py`) with 3-source hunting (`meta_ads`, `fb_search`, `google_maps`), strict Bangladesh Facebook Page + No-Website verification (Playwright + DNS + Gemini), remote job polling (`GET /api/leads/hunt-status`), and batch staging (`POST /api/leads/stage`).
- **`v1.0.2`**: Pre-Phase modular MVC skeleton, LangChain multi-LLM router + Gemini API live test (`/ai/test`), APScheduler & SQLite WAL init, and `ai_status` bridge.
- **`v1.0.1`**: Dynamic `VERSION` reading for `/health` and sync payload, `4.0s` Core-VPS snapshot fetch timeout, and zero-`.env` default sync URL.
- **`v1.0.0`**: Initial `ponnostack_agent` FastAPI service and background sync loop under `C:\Core-VPS`.
