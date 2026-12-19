import importlib
from pathlib import Path
from typing import List
from fastapi import FastAPI
from core.config import settings
from core.logger import get_logger

logger = get_logger("core.router_registry")


def register_all_routes(app: FastAPI) -> List[str]:
    mounted: List[str] = []
    routes_dir = settings.BASE_DIR / "routes"
    if not routes_dir.is_dir():
        return mounted
    for file in sorted(routes_dir.glob("*_route.py")):
        mod_name = f"routes.{file.stem}"
        mod = importlib.import_module(mod_name)
        router = getattr(mod, "router", None)
        if router is not None:
            app.include_router(router)
            mounted.append(mod_name)
            logger.info("Auto-registered route module: %s", mod_name)
    return mounted
