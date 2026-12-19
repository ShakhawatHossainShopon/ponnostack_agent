from typing import Any, Dict, List, Optional
from langchain_core.messages import HumanMessage
from core.config import settings
from core.logger import get_logger

logger = get_logger("ai.llm_router")


class LLMRouter:
    """
    LangChain Multi-LLM Free Fallback Router:
      1. Google Gemini (`gemini-2.5-flash`)
      2. Groq (`llama-3.3-70b-versatile`)
      3. OpenRouter (`meta-llama/llama-3.3-70b-instruct:free`)
    """

    def __init__(self) -> None:
        self.last_ai_status: Dict[str, Any] = {
            "gemini_connected": False,
            "ai_model": "gemini-3.5-flash-lite",
            "last_ai_error": None,
        }

    def _build_candidates(self) -> List[tuple[str, Any]]:
        candidates: List[tuple[str, Any]] = []
        if settings.GEMINI_API_KEY:
            from langchain_google_genai import ChatGoogleGenerativeAI
            candidates.append((
                "gemini-3.5-flash-lite",
                ChatGoogleGenerativeAI(
                    model="gemini-3.5-flash-lite",
                    google_api_key=settings.GEMINI_API_KEY,
                    temperature=0.2,
                ),
            ))
        if settings.GROQ_API_KEY:
            from langchain_groq import ChatGroq
            candidates.append((
                "groq/llama-3.3-70b-versatile",
                ChatGroq(
                    model="llama-3.3-70b-versatile",
                    api_key=settings.GROQ_API_KEY,
                    temperature=0.2,
                ),
            ))
        if settings.OPENROUTER_API_KEY:
            from langchain_openai import ChatOpenAI
            candidates.append((
                "openrouter/llama-3.3-70b-free",
                ChatOpenAI(
                    model="meta-llama/llama-3.3-70b-instruct:free",
                    api_key=settings.OPENROUTER_API_KEY,
                    base_url="https://openrouter.ai/api/v1",
                    temperature=0.2,
                ),
            ))
        return candidates

    def invoke(self, prompt: str) -> Dict[str, Any]:
        candidates = self._build_candidates()
        if not candidates:
            err = "No LLM API keys configured (GEMINI_API_KEY / GROQ_API_KEY / OPENROUTER_API_KEY)"
            self.last_ai_status = {"gemini_connected": False, "ai_model": None, "last_ai_error": err}
            return {"ok": False, "model": None, "response": None, "error": err}

        last_err: Optional[str] = None
        for model_name, llm in candidates:
            try:
                res = llm.invoke([HumanMessage(content=prompt)])
                text = getattr(res, "content", str(res))
                if isinstance(text, list):
                    text = " ".join(str(part.get("text", part) if isinstance(part, dict) else part) for part in text).strip()
                self.last_ai_status = {
                    "gemini_connected": model_name.startswith("gemini"),
                    "ai_model": model_name,
                    "last_ai_error": None,
                }
                return {"ok": True, "model": model_name, "response": str(text).strip(), "error": None}
            except Exception as exc:
                last_err = str(exc)
                logger.warning("LLM provider '%s' failed: %s", model_name, last_err)

        self.last_ai_status = {
            "gemini_connected": False,
            "ai_model": candidates[0][0],
            "last_ai_error": last_err,
        }
        return {"ok": False, "model": candidates[0][0], "response": None, "error": last_err}

    def test_gemini_connection(self) -> Dict[str, Any]:
        model_name = "gemini-3.5-flash-lite"
        if not settings.GEMINI_API_KEY:
            err = "GEMINI_API_KEY not configured in .env"
            self.last_ai_status = {"gemini_connected": False, "ai_model": model_name, "last_ai_error": err}
            return {"connected": False, "model": model_name, "response": None, "error": err}
        try:
            from langchain_google_genai import ChatGoogleGenerativeAI
            llm = ChatGoogleGenerativeAI(
                model=model_name,
                google_api_key=settings.GEMINI_API_KEY,
                temperature=0.0,
            )
            res = llm.invoke([HumanMessage(content="Reply with exactly: PONNOSTACK_GEMINI_OK")])
            text = getattr(res, "content", str(res))
            if isinstance(text, list):
                text = " ".join(str(part.get("text", part) if isinstance(part, dict) else part) for part in text).strip()
            self.last_ai_status = {
                "gemini_connected": True,
                "ai_model": model_name,
                "last_ai_error": None,
            }
            return {"connected": True, "model": model_name, "response": str(text).strip(), "error": None}
        except Exception as exc:
            err = str(exc)
            logger.warning("Gemini connection test failed: %s", err)
            self.last_ai_status = {"gemini_connected": False, "ai_model": model_name, "last_ai_error": err}
            return {"connected": False, "model": model_name, "response": None, "error": err}


llm_router = LLMRouter()
