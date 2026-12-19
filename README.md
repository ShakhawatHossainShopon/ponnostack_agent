# PonnoStack Agent (`v1.0.2`)

Modular FastAPI AI Agent platform supervised by `C:\Core-VPS` (`Core_VPS_Sentinel`, Port `5060`), with LangChain multi-LLM fallback (`gemini-2.5-flash` → `groq` → `openrouter`), SQLite WAL state (`data/ponnostack_agent.db`), APScheduler skeleton, and live telemetry bridge to `Ponnostack/backend` (`https://ponnostack.shop/backend/api/vps/sync`).

## Endpoints (`127.0.0.1:5060`)
- `GET /health` — Service status, version, uptime, `ai_status`, discovered `departments`
- `GET /ai/test` — Live Gemini API connectivity smoke test

## Release Log
- **`v1.0.2`**: Pre-Phase modular MVC skeleton (`core/`, `ai/`, `departments/`, `services/`, `controllers/`, `routes/`), LangChain multi-LLM router + Gemini API live test (`/ai/test`), APScheduler & SQLite WAL init, and `ai_status` bridge in `/api/vps/sync`.
- **`v1.0.1`**: Dynamic `VERSION` reading for `/health` and sync payload, `4.0s` Core-VPS snapshot fetch timeout, and zero-`.env` default sync URL (`https://ponnostack.shop/backend/api/vps/sync`).
- **`v1.0.0`**: Initial `ponnostack_agent` FastAPI service and background sync loop under `C:\Core-VPS`.
