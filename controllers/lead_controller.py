from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field
from departments.lead_dept import lead_department
from services.scheduler_service import scheduler_service


class HuntRequest(BaseModel):
    keywords: List[str] = Field(..., min_length=1, max_length=10)
    limit: int = Field(default=20, ge=1, le=100)
    sources: List[str] = Field(default_factory=lambda: ["meta_ads", "fb_search", "google_maps"])
    stage_url: Optional[str] = None


def start_hunt(payload: HuntRequest) -> Dict[str, Any]:
    clean_kws = [k.strip() for k in payload.keywords if k and k.strip()][:5]
    if not clean_kws:
        return {"success": False, "data": None, "message": "At least 1 non-empty keyword is required"}

    status_now = lead_department.get_status()
    if status_now.get("state") in ("HUNTING", "VERIFYING", "STAGING"):
        return {
            "success": False,
            "data": status_now,
            "message": f"Hunt already active (batch {status_now.get('batch_id')})",
        }

    batch_id = lead_department.prepare_batch(
        keywords=clean_kws,
        limit=payload.limit,
        sources=payload.sources,
        stage_url=payload.stage_url,
    )
    scheduler_service.submit_task(lead_department.run_batch, batch_id)
    return {
        "success": True,
        "data": {"batch_id": batch_id, "status": lead_department.get_status()},
        "message": f"Hunt batch {batch_id} started",
    }


def stop_hunt() -> Dict[str, Any]:
    st = lead_department.stop_hunt()
    return {"success": True, "data": st, "message": "Stop signal sent to active hunt"}


def get_hunt_status() -> Dict[str, Any]:
    return {"success": True, "data": lead_department.get_status(), "message": "Lead hunt status"}
