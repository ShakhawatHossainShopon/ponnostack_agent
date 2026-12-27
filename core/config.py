import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env", override=True)


def _read_version() -> str:
    vf = BASE_DIR / "VERSION"
    if vf.is_file():
        val = vf.read_text(encoding="utf-8").strip()
        if val:
            return val
    return "1.0.2"


class Settings:
    BASE_DIR: Path = BASE_DIR
    DATA_DIR: Path = BASE_DIR / "data"
    LOG_DIR: Path = BASE_DIR / "logs"
    DB_PATH: Path = DATA_DIR / "ponnostack_agent.db"
    VERSION: str = _read_version()

    HOST: str = os.getenv("HOST", "127.0.0.1").strip() or "127.0.0.1"
    PORT: int = int(os.getenv("PORT", "5060"))

    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "").strip()
    GROQ_API_KEY: str = os.getenv("GROQ_API_KEY", "").strip()
    OPENROUTER_API_KEY: str = os.getenv("OPENROUTER_API_KEY", "").strip()
    FB_PAGE_ID: str = os.getenv("FB_PAGE_ID", "").strip()
    FB_PAGE_ACCESS_TOKEN: str = os.getenv("FB_PAGE_ACCESS_TOKEN", "").strip()

    PONNOSTACK_BASE_URL: str = (
        os.getenv("PONNOSTACK_BASE_URL", "https://ponnostack.shop/backend").strip()
        or "https://ponnostack.shop/backend"
    ).rstrip("/")
    PONNOSTACK_SYNC_URL: str = (
        os.getenv("PONNOSTACK_SYNC_URL", "").strip()
        or f"{PONNOSTACK_BASE_URL}/api/vps/sync"
    )
    PONNOSTACK_VPS_KEY: str = os.getenv("PONNOSTACK_VPS_KEY", "").strip()
    PONNOSTACK_LEAD_STAGE_URL: str = (
        os.getenv("PONNOSTACK_LEAD_STAGE_URL", "").strip()
        or f"{PONNOSTACK_BASE_URL}/api/ai-workspace/stage-leads"
    )
    CORE_VPS_URL: str = (
        os.getenv("CORE_VPS_URL", "http://127.0.0.1:5050/api/core/snapshot").strip()
        or "http://127.0.0.1:5050/api/core/snapshot"
    )
    SYNC_INTERVAL: int = max(2, int(os.getenv("SYNC_INTERVAL", "5")))


settings = Settings()
