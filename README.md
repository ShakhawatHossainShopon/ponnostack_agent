# PonnoStack Agent (`v1.0.1`)

Lightweight FastAPI background agent supervised by `C:\Core-VPS` (`Core_VPS_Sentinel`, Port `5060`), bridging live `Core-VPS` hardware, power, and service telemetry to `Ponnostack/backend` (`https://ponnostack.shop/backend/api/vps/sync`).

## Endpoints (`127.0.0.1:5060`)
- `GET /health` — Returns `{ service: "ponnostack_agent", version, port, status, uptime_seconds }`

## Release Log
- **`v1.0.1`**: Dynamic `VERSION` reading for `/health` and sync payload, `4.0s` Core-VPS snapshot fetch timeout, and zero-`.env` default sync URL (`https://ponnostack.shop/backend/api/vps/sync`).
- **`v1.0.0`**: Initial `ponnostack_agent` FastAPI service and background sync loop under `C:\Core-VPS`.
