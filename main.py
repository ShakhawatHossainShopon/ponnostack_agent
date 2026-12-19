import os
import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

import requests
import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env", override=True)

VERSION = (BASE_DIR / "VERSION").read_text(encoding="utf-8").strip() if (BASE_DIR / "VERSION").exists() else "1.0.0"
PONNOSTACK_SYNC_URL = os.getenv("PONNOSTACK_SYNC_URL", "").strip() or "https://ponnostack.shop/backend/api/vps/sync"
PONNOSTACK_VPS_KEY = os.getenv("PONNOSTACK_VPS_KEY", "").strip()
CORE_VPS_URL = os.getenv("CORE_VPS_URL", "http://127.0.0.1:5050/api/core/snapshot").strip()
SYNC_INTERVAL = max(2, int(os.getenv("SYNC_INTERVAL", "5")))
HOST = os.getenv("HOST", "127.0.0.1").strip()
PORT = int(os.getenv("PORT", "5060"))

START_MONOTONIC = time.monotonic()
_stop_event = threading.Event()
_sync_thread: Optional[threading.Thread] = None
_session = requests.Session()


def _uptime_seconds() -> int:
    return max(0, int(time.monotonic() - START_MONOTONIC))


def _fetch_core_vps() -> Optional[Dict[str, Any]]:
    try:
        r = _session.get(CORE_VPS_URL, timeout=4.0)
        if r.status_code == 200:
            body = r.json()
            if body.get("success") and isinstance(body.get("data"), dict):
                return body["data"]
    except Exception:
        pass
    return None


def _slim_core_vps(raw: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    svcs_wrap = raw.get("services") or {}
    slim_svcs = [
        {
            "service_id": s.get("service_id"),
            "display_name": s.get("display_name"),
            "owner_app": s.get("owner_app"),
            "runtime_status": s.get("runtime_status"),
            "local_port": s.get("local_port"),
            "pid": s.get("pid"),
            "health_ok": s.get("health_ok"),
        }
        for s in (svcs_wrap.get("services") or [])
    ]
    return {
        "version": raw.get("version"),
        "vps_status": raw.get("vps_status"),
        "vps_mode": raw.get("vps_mode"),
        "lid_state": raw.get("lid_state"),
        "power": raw.get("power"),
        "system_health": raw.get("system_health"),
        "services": {
            "total_count": svcs_wrap.get("total_count", len(slim_svcs)),
            "enabled_count": svcs_wrap.get("enabled_count", 0),
            "running_count": svcs_wrap.get("running_count", 0),
            "services": slim_svcs,
        },
    }


def sync_once() -> bool:
    core_vps = _slim_core_vps(_fetch_core_vps())
    if not PONNOSTACK_SYNC_URL:
        return False
    payload = {
        "agent_status": {
            "service": "ponnostack_agent",
            "version": VERSION,
            "port": PORT,
            "status": "ONLINE",
            "uptime_seconds": _uptime_seconds(),
        },
        "core_vps": core_vps,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "PonnoStackAgent/1.0",
    }
    if PONNOSTACK_VPS_KEY:
        payload["vps_key"] = PONNOSTACK_VPS_KEY
        headers["X-VPS-Key"] = PONNOSTACK_VPS_KEY
    try:
        r = _session.post(
            PONNOSTACK_SYNC_URL,
            json=payload,
            headers=headers,
            timeout=5,
        )
        return r.status_code == 200
    except Exception:
        return False


def _sync_loop() -> None:
    while not _stop_event.is_set():
        sync_once()
        _stop_event.wait(SYNC_INTERVAL)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _sync_thread
    _stop_event.clear()
    _sync_thread = threading.Thread(target=_sync_loop, name="ponnostack-sync-loop", daemon=True)
    _sync_thread.start()
    try:
        yield
    finally:
        _stop_event.set()
        if _sync_thread and _sync_thread.is_alive():
            _sync_thread.join(timeout=3)


app = FastAPI(title="PonnoStack Agent", version=VERSION, lifespan=lifespan)


@app.get("/health")
def health() -> Dict[str, Any]:
    return {
        "success": True,
        "data": {
            "service": "ponnostack_agent",
            "version": VERSION,
            "port": PORT,
            "status": "ONLINE",
            "uptime_seconds": _uptime_seconds(),
        },
    }


if __name__ == "__main__":
    uvicorn.run("main:app", host=HOST, port=PORT, reload=False)
