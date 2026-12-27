import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional
import requests
from ai.llm_router import llm_router
from core.config import settings
from core.logger import get_logger

logger = get_logger("services.sync_service")
START_MONOTONIC = time.monotonic()


def get_uptime_seconds() -> int:
    return max(0, int(time.monotonic() - START_MONOTONIC))


class SyncService:
    def __init__(self) -> None:
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._session = requests.Session()

    def _fetch_core_vps(self) -> Optional[Dict[str, Any]]:
        try:
            r = self._session.get(settings.CORE_VPS_URL, timeout=4.0)
            if r.status_code == 200:
                body = r.json()
                if body.get("success") and isinstance(body.get("data"), dict):
                    return body["data"]
        except Exception:
            pass
        return None

    @staticmethod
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
                "version": s.get("version"),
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

    def sync_once(self) -> bool:
        core_vps = self._slim_core_vps(self._fetch_core_vps())
        if not settings.PONNOSTACK_SYNC_URL:
            return False

        try:
            from departments.lead_dept import lead_department
            lead_department.poll_remote_jobs()
        except Exception:
            pass

        try:
            from departments.social_dept import social_department
            social_department.poll_remote_jobs()
        except Exception:
            pass

        ai_status = dict(llm_router.last_ai_status)
        payload: Dict[str, Any] = {
            "agent_status": {
                "service": "ponnostack_agent",
                "version": settings.VERSION,
                "port": settings.PORT,
                "status": "ONLINE",
                "uptime_seconds": get_uptime_seconds(),
                "ai_status": ai_status,
                "departments": ["lead_dept", "social_dept"],
            },
            "ai_status": ai_status,
            "core_vps": core_vps,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "PonnoStackAgent/1.0",
        }
        if settings.PONNOSTACK_VPS_KEY:
            payload["vps_key"] = settings.PONNOSTACK_VPS_KEY
            headers["X-VPS-Key"] = settings.PONNOSTACK_VPS_KEY
        try:
            r = self._session.post(settings.PONNOSTACK_SYNC_URL, json=payload, headers=headers, timeout=5)
            return r.status_code == 200
        except Exception:
            return False

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            self.sync_once()
            self._stop_event.wait(settings.SYNC_INTERVAL)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="ponnostack-sync-loop", daemon=True)
        self._thread.start()
        logger.info("SyncService started (target=%s, interval=%ss)", settings.PONNOSTACK_SYNC_URL, settings.SYNC_INTERVAL)

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3)
        logger.info("SyncService stopped")


sync_service = SyncService()
