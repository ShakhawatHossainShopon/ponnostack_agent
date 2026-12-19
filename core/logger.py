import logging
from logging.handlers import RotatingFileHandler
from core.config import settings

_CONFIGURED = False


def get_logger(name: str) -> logging.Logger:
    global _CONFIGURED
    if not _CONFIGURED:
        settings.LOG_DIR.mkdir(parents=True, exist_ok=True)
        fmt = logging.Formatter("%(asctime)s | %(levelname)-7s | %(name)s | %(message)s", "%Y-%m-%d %H:%M:%S")
        fh = RotatingFileHandler(settings.LOG_DIR / "ponnostack_agent.log", maxBytes=1_048_576, backupCount=3, encoding="utf-8")
        fh.setFormatter(fmt)
        root = logging.getLogger("ponnostack_agent")
        root.setLevel(logging.INFO)
        if not root.handlers:
            root.addHandler(fh)
        _CONFIGURED = True
    return logging.getLogger(f"ponnostack_agent.{name}")
