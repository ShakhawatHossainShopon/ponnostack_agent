from contextlib import asynccontextmanager
import uvicorn
from fastapi import FastAPI
from ai.llm_router import llm_router
from core.config import settings
from core.database import init_db
from core.logger import get_logger
from core.router_registry import register_all_routes
from departments import discover_departments
from services.scheduler_service import scheduler_service
from services.sync_service import sync_service

logger = get_logger("main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    discover_departments()
    ai_res = llm_router.test_gemini_connection()
    logger.info("Startup Gemini check: connected=%s model=%s err=%s", ai_res.get("connected"), ai_res.get("model"), ai_res.get("error"))
    scheduler_service.start()
    sync_service.start()
    try:
        yield
    finally:
        sync_service.stop()
        scheduler_service.stop()


app = FastAPI(title="PonnoStack Agent", version=settings.VERSION, lifespan=lifespan)
REGISTERED_ROUTES = register_all_routes(app)

if __name__ == "__main__":
    uvicorn.run("main:app", host=settings.HOST, port=settings.PORT, reload=False)
