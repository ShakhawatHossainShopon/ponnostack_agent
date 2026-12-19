from typing import Any, Dict
from ai.llm_router import llm_router
from core.config import settings
from departments import discover_departments
from services.sync_service import get_uptime_seconds


def get_health() -> Dict[str, Any]:
    return {
        "success": True,
        "data": {
            "service": "ponnostack_agent",
            "version": settings.VERSION,
            "port": settings.PORT,
            "status": "ONLINE",
            "uptime_seconds": get_uptime_seconds(),
            "ai_status": llm_router.last_ai_status,
            "departments": discover_departments(),
        },
    }


def test_ai() -> Dict[str, Any]:
    res = llm_router.test_gemini_connection()
    return {
        "success": bool(res.get("connected")),
        "data": res,
        "message": "Gemini connected" if res.get("connected") else (res.get("error") or "Gemini test failed"),
    }
