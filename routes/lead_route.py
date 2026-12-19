from fastapi import APIRouter
from controllers.lead_controller import HuntRequest, get_hunt_status, start_hunt, stop_hunt

router = APIRouter(tags=["leads"])


@router.post("/leads/hunt")
def api_leads_hunt(payload: HuntRequest):
    return start_hunt(payload)


@router.post("/leads/stop")
def api_leads_stop():
    return stop_hunt()


@router.get("/leads/status")
def api_leads_status():
    return get_hunt_status()
