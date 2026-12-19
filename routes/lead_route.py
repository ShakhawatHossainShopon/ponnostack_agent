from fastapi import APIRouter
from pydantic import BaseModel
from ai.prompts.lead_qualify import research_bd_keywords
from controllers.lead_controller import HuntRequest, get_hunt_status, start_hunt, stop_hunt

router = APIRouter(tags=["leads"])


class KeywordResearchReq(BaseModel):
    topic: str = ""
    method_type: str = "meta_ads"
    count: int = 8


@router.post("/leads/research-keywords")
def api_research_keywords(payload: KeywordResearchReq):
    kws = research_bd_keywords(payload.topic, payload.method_type, payload.count)
    return {"success": True, "data": {"keywords": kws}, "message": f"Researched {len(kws)} keywords"}


@router.post("/leads/hunt")
def api_leads_hunt(payload: HuntRequest):
    return start_hunt(payload)


@router.post("/leads/stop")
def api_leads_stop():
    return stop_hunt()


@router.get("/leads/status")
def api_leads_status():
    return get_hunt_status()
