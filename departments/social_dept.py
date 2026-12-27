import base64
import json
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Tuple
from urllib.parse import quote
import requests

from ai.llm_router import llm_router
from core.config import settings
from core.logger import get_logger

logger = get_logger("departments.social_dept")
DEPARTMENT_ID = "social_dept"
BDT = timezone(timedelta(hours=6))


class SocialDepartment:
    """
    Dept 2 · Social Media & Facebook Page Auto-Poster:
      1) Polls AI Workspace for GENERATING draft requests -> creates marketing caption + image via Gemini.
      2) Polls AI Workspace for due SCHEDULED posts -> uploads photo + caption to Facebook Graph API.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._busy_gen = False
        self._busy_pub = False
        self._last_poll_ts = 0.0
        self._session = requests.Session()
        self.last_status: str = "IDLE"
        self.last_error: str = ""

    def _headers(self) -> Dict[str, str]:
        h = {
            "Content-Type": "application/json",
            "User-Agent": "PonnoStackAgent/1.2",
        }
        if settings.PONNOSTACK_VPS_KEY:
            h["X-VPS-Key"] = settings.PONNOSTACK_VPS_KEY
        return h

    def _api(self, path: str) -> str:
        return f"{settings.PONNOSTACK_BASE_URL}{path}"

    def _generate_caption_and_image_prompt(
        self, universal_prompt: str, topic_hint: str
    ) -> Tuple[str, str]:
        topic_line = f"Specific Topic/Angle for this post: {topic_hint}" if topic_hint else (
            "Choose a fresh, high-converting marketing angle for PonnoStack (e-commerce website builder "
            "for Bangladesh F-commerce / Facebook page sellers — easy COD order management, Steadfast/Pathao "
            "courier integration, custom store in minutes, low monthly fee)."
        )
        prompt = f"""You are the Senior Social Media Marketing Strategist for PonnoStack (ponnostack.shop) in Bangladesh.

UNIVERSAL BRAND & DESIGN INSTRUCTIONS FROM OWNER:
{universal_prompt}

{topic_line}

Return ONLY a valid JSON object (no markdown fences) with exactly 2 keys:
{{
  "caption": "Engaging Facebook marketing post in natural Bengali/Banglish (with hook, 3-4 short bullet benefits, clear CTA to ponnostack.shop / inbox, and 4-6 relevant hashtags)",
  "image_prompt": "Detailed English prompt for a clean, modern, high-converting 1:1 square Facebook marketing poster image matching the owner's design & layout instructions. Keep any text minimal, bold, and crisp, with emerald green and clean white modern SaaS e-commerce aesthetics."
}}
"""
        res = llm_router.invoke(prompt)
        if not res.get("ok") or not res.get("response"):
            raise RuntimeError(res.get("error") or "LLM failed to generate caption")

        raw = str(res["response"]).strip()
        raw = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.IGNORECASE)
        raw = re.sub(r"\s*```$", "", raw).strip()

        try:
            data = json.loads(raw)
        except Exception:
            m = re.search(r"\{.*\}", raw, re.DOTALL)
            if not m:
                raise RuntimeError("LLM response was not valid JSON")
            data = json.loads(m.group(0))

        caption = str(data.get("caption") or "").strip()
        image_prompt = str(data.get("image_prompt") or "").strip()
        if not caption:
            raise RuntimeError("Generated caption was empty")
        if not image_prompt:
            image_prompt = f"Modern emerald green and white Bangladesh e-commerce SaaS promotional graphic for PonnoStack: {topic_hint or 'Launch your online store'}"
        return caption, image_prompt

    def _generate_image_bytes(self, image_prompt: str) -> Tuple[bytes, str, str]:
        """
        Generates a 1080x1080 marketing image:
          1) Google Gemini native image generation (`gemini-2.5-flash-image` / `imagen-3.0-generate-002`)
          2) Free fallback via Pollinations.ai if Gemini image quota/model is unavailable on the key.
        Returns (image_bytes, mime_type, provider_name).
        """
        api_key = settings.GEMINI_API_KEY
        if api_key:
            # Try Gemini native image generation endpoint
            for model in ("gemini-2.5-flash-image", "gemini-2.0-flash-exp-image-generation"):
                try:
                    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
                    body = {
                        "contents": [{"parts": [{"text": image_prompt}]}],
                        "generationConfig": {"responseModalities": ["IMAGE", "TEXT"]},
                    }
                    r = self._session.post(url, json=body, timeout=60)
                    if r.status_code == 200:
                        payload = r.json()
                        for cand in payload.get("candidates") or []:
                            for part in (cand.get("content") or {}).get("parts") or []:
                                inline = part.get("inlineData") or part.get("inline_data")
                                if inline and inline.get("data"):
                                    mime = inline.get("mimeType") or inline.get("mime_type") or "image/png"
                                    return base64.b64decode(inline["data"]), mime, model
                except Exception as exc:
                    logger.warning("Gemini image model %s skipped: %s", model, exc)

            # Try Imagen 3 predict endpoint
            try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/imagen-3.0-generate-002:predict?key={api_key}"
                body = {
                    "instances": [{"prompt": image_prompt}],
                    "parameters": {"sampleCount": 1, "aspectRatio": "1:1"},
                }
                r = self._session.post(url, json=body, timeout=60)
                if r.status_code == 200:
                    preds = r.json().get("predictions") or []
                    if preds and preds[0].get("bytesBase64Encoded"):
                        mime = preds[0].get("mimeType") or "image/png"
                        return base64.b64decode(preds[0]["bytesBase64Encoded"]), mime, "imagen-3.0-generate-002"
            except Exception as exc:
                logger.warning("Imagen 3 endpoint skipped: %s", exc)

        # Reliable free fallback so the wizard always produces an image even if Gemini image quota is 429
        try:
            seed = int(time.time()) % 999999
            fb_url = (
                f"https://image.pollinations.ai/prompt/{quote(image_prompt[:600])}"
                f"?width=1080&height=1080&nologo=true&seed={seed}"
            )
            r = self._session.get(fb_url, timeout=60)
            if r.status_code == 200 and len(r.content) > 5000:
                mime = r.headers.get("content-type", "image/jpeg").split(";")[0].strip()
                return r.content, mime, "pollinations-fallback"
        except Exception as exc:
            logger.warning("Fallback image generator error: %s", exc)

        raise RuntimeError("Could not generate image via Gemini or fallback provider.")

    def _handle_generation_job(self, job: Dict[str, Any], universal_prompt: str) -> None:
        post_id = job.get("id")
        topic_hint = str(job.get("topic_hint") or "").strip()
        regen_image_only = bool(job.get("regenerate_image_only"))
        existing_caption = str(job.get("caption") or "").strip()
        existing_img_prompt = str(job.get("image_prompt") or "").strip()

        try:
            self.last_status = f"GENERATING_POST_{post_id}"
            if regen_image_only and existing_caption and existing_img_prompt:
                caption = existing_caption
                image_prompt = existing_img_prompt
            else:
                caption, image_prompt = self._generate_caption_and_image_prompt(
                    universal_prompt=universal_prompt,
                    topic_hint=topic_hint,
                )

            img_bytes, mime, provider = self._generate_image_bytes(image_prompt)
            b64 = base64.b64encode(img_bytes).decode("ascii")

            payload = {
                "post_id": post_id,
                "ok": True,
                "caption": caption,
                "image_prompt": image_prompt,
                "image_base64": b64,
                "image_mime": mime,
                "provider": provider,
                "vps_key": settings.PONNOSTACK_VPS_KEY,
            }
            r = self._session.post(
                self._api("/api/social/generation-result"),
                json=payload,
                headers=self._headers(),
                timeout=30,
            )
            if r.status_code != 200:
                logger.error("Failed to report generation result for post %s: HTTP %s %s", post_id, r.status_code, r.text[:200])
            else:
                logger.info("Social post #%s generated successfully (%s)", post_id, provider)
            self.last_status = "IDLE"
            self.last_error = ""
        except Exception as exc:
            logger.error("Generation job #%s failed: %s", post_id, exc)
            self.last_status = "ERROR"
            self.last_error = str(exc)
            try:
                self._session.post(
                    self._api("/api/social/generation-result"),
                    json={
                        "post_id": post_id,
                        "ok": False,
                        "error": str(exc),
                        "vps_key": settings.PONNOSTACK_VPS_KEY,
                    },
                    headers=self._headers(),
                    timeout=15,
                )
            except Exception:
                pass
        finally:
            self._busy_gen = False

    def _publish_to_facebook(
        self,
        post: Dict[str, Any],
        page_id: str,
        access_token: str,
    ) -> Tuple[str, str]:
        caption = str(post.get("caption") or "").strip()
        image_url = str(post.get("image_full_url") or post.get("image_url") or "").strip()

        if not page_id or not access_token:
            raise RuntimeError("FB_PAGE_ID or FB_PAGE_ACCESS_TOKEN is not configured.")

        if image_url:
            # Download image bytes first and upload directly as multipart file to Meta Graph API
            # (works even if image_url is on localhost/private host or protected!)
            img_resp = self._session.get(image_url, timeout=30)
            if img_resp.status_code == 200 and len(img_resp.content) > 1000:
                mime = img_resp.headers.get("content-type", "image/png").split(";")[0].strip()
                ext = "jpg" if "jpeg" in mime or "jpg" in mime else "png"
                url = f"https://graph.facebook.com/v21.0/{page_id}/photos"
                resp = self._session.post(
                    url,
                    data={
                        "caption": caption,
                        "published": "true",
                        "access_token": access_token,
                    },
                    files={"source": (f"ponnostack_post.{ext}", img_resp.content, mime)},
                    timeout=60,
                )
            else:
                url = f"https://graph.facebook.com/v21.0/{page_id}/photos"
                resp = self._session.post(
                    url,
                    data={
                        "url": image_url,
                        "caption": caption,
                        "published": "true",
                        "access_token": access_token,
                    },
                    timeout=60,
                )
        else:
            url = f"https://graph.facebook.com/v21.0/{page_id}/feed"
            resp = self._session.post(
                url,
                data={
                    "message": caption,
                    "access_token": access_token,
                },
                timeout=30,
            )

        body = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
        if resp.status_code != 200 or body.get("error"):
            err_msg = (body.get("error") or {}).get("message") or resp.text[:300]
            raise RuntimeError(f"Facebook API error ({resp.status_code}): {err_msg}")

        fb_post_id = str(body.get("post_id") or body.get("id") or "").strip()
        fb_post_url = f"https://www.facebook.com/{fb_post_id}" if fb_post_id else ""
        return fb_post_id, fb_post_url

    def _handle_publish_job(self, post: Dict[str, Any], fb_cfg: Dict[str, Any]) -> None:
        post_id = post.get("id")
        page_id = str(fb_cfg.get("fb_page_id") or settings.FB_PAGE_ID or "").strip()
        token = str(fb_cfg.get("fb_page_access_token") or settings.FB_PAGE_ACCESS_TOKEN or "").strip()

        try:
            self.last_status = f"PUBLISHING_POST_{post_id}"
            fb_post_id, fb_post_url = self._publish_to_facebook(post, page_id, token)
            self._session.post(
                self._api("/api/social/publish-result"),
                json={
                    "post_id": post_id,
                    "ok": True,
                    "fb_post_id": fb_post_id,
                    "fb_post_url": fb_post_url,
                    "vps_key": settings.PONNOSTACK_VPS_KEY,
                },
                headers=self._headers(),
                timeout=20,
            )
            logger.info("Published FB post #%s -> %s", post_id, fb_post_id)
            self.last_status = "IDLE"
            self.last_error = ""
        except Exception as exc:
            logger.error("Failed to publish FB post #%s: %s", post_id, exc)
            self.last_status = "ERROR"
            self.last_error = str(exc)
            try:
                self._session.post(
                    self._api("/api/social/publish-result"),
                    json={
                        "post_id": post_id,
                        "ok": False,
                        "error": str(exc),
                        "vps_key": settings.PONNOSTACK_VPS_KEY,
                    },
                    headers=self._headers(),
                    timeout=15,
                )
            except Exception:
                pass
        finally:
            self._busy_pub = False

    def poll_remote_jobs(self) -> None:
        """Called from SyncService every ~5s; dispatches pending AI generations & due FB posts."""
        if not settings.PONNOSTACK_BASE_URL:
            return

        now = time.monotonic()
        if now - self._last_poll_ts < 4.0:
            return
        self._last_poll_ts = now

        from services.scheduler_service import scheduler_service

        try:
            r = self._session.get(
                self._api("/api/social/agent-poll"),
                params={"vps_key": settings.PONNOSTACK_VPS_KEY} if settings.PONNOSTACK_VPS_KEY else None,
                headers=self._headers(),
                timeout=6,
            )
            if r.status_code != 200:
                return
            body = r.json()
            data = body.get("data") or {}
        except Exception:
            return

        gen_job = data.get("pending_generation")
        if gen_job and not self._busy_gen:
            self._busy_gen = True
            universal_prompt = str(data.get("universal_prompt") or "")
            scheduler_service.submit_task(self._handle_generation_job, gen_job, universal_prompt)

        due_post = data.get("due_post")
        if due_post and not self._busy_pub:
            self._busy_pub = True
            fb_cfg = data.get("fb_config") or {}
            scheduler_service.submit_task(self._handle_publish_job, due_post, fb_cfg)


social_department = SocialDepartment()
