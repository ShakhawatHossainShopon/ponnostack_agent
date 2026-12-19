import importlib
from pathlib import Path
from typing import List
from core.config import settings
from core.logger import get_logger

logger = get_logger("departments")


def discover_departments() -> List[str]:
    """
    Auto-discovers department modules under `departments/*/` or `departments/*_dept.py`.
    Pre-Phase: 0 active departments yet.
    """
    discovered: List[str] = []
    dept_dir = settings.BASE_DIR / "departments"
    if not dept_dir.is_dir():
        return discovered
    for item in sorted(dept_dir.iterdir()):
        if item.name.startswith("_"):
            continue
        if item.is_dir() and (item / "__init__.py").is_file():
            mod_name = f"departments.{item.name}"
            importlib.import_module(mod_name)
            discovered.append(mod_name)
            logger.info("Discovered department package: %s", mod_name)
        elif item.is_file() and item.name.endswith("_dept.py"):
            mod_name = f"departments.{item.stem}"
            importlib.import_module(mod_name)
            discovered.append(mod_name)
            logger.info("Discovered department module: %s", mod_name)
    return discovered
