import base64
import json
import re
import threading
import time
from datetime import timedelta, timezone
from typing import Any, Dict, Tuple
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
      1) Polls AI Workspace for GENERATING draft requests -> creates marketing caption &/or image
         using separate Caption Prompt + Image Design Preset + Layout Preset + per-post tweaks.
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
        self,
        caption_prompt: str,
        image_design_prompt: str,
        layout_preset_name: str,
        layout_preset_rules: str,
        caption_hint: str,
        image_hint: str,
        mode: str = "both",
    ) -> Tuple[str, str]:
        caption_topic = caption_hint or (
            "Choose a fresh, high-converting marketing angle for PonnoStack (e-commerce website builder "
            "for Bangladesh Facebook sellers — COD order management, Steadfast/Pathao courier integration, "
            "launch own website in minutes)."
        )
        image_custom = image_hint or (
            "Match the caption's main marketing message cleanly using the selected visual layout preset."
        )

        prompt = f"""You are the Senior Social Media Copywriter & Creative Director for PonnoStack (ponnostack.shop) in Bangladesh.

=== 1. UNIVERSAL CAPTION / ARTICLE GUIDELINES ===
{caption_prompt}

=== 2. THIS POST'S CAPTION / ARTICLE INSTRUCTION ===
{caption_topic}

=== 3. UNIVERSAL IMAGE DESIGN & BRAND GUIDELINES ===
{image_design_prompt}

=== 4. SELECTED VISUAL LAYOUT PRESET ({layout_preset_name}) ===
{layout_preset_rules}

=== 5. THIS POST'S IMAGE / UNIQUE LAYOUT TWEAKS ===
{image_custom}

Return ONLY a valid JSON object (no markdown fences) with exactly 2 keys:
{{
  "caption": "Engaging Facebook marketing article/caption following Sections 1 & 2 (scroll-stopping hook, 3-4 crisp bullet points, strong CTA to ponnostack.shop/inbox, 4-6 relevant hashtags)",
  "image_prompt": "Detailed English visual generation prompt combining Sections 3, 4 & 5 — specify exact layout, background, focal elements, bold crisp minimal text placement, typography style, and color palette for a 1:1 square Facebook poster."
}}
"""
        res = llm_router.invoke(prompt)
        if not res.get("ok") or not res.get("response"):
            raise RuntimeError(res.get("error") or "LLM failed to generate caption/image prompt")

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
        if mode != "image_only" and not caption:
            raise RuntimeError("Generated caption was empty")
        if not image_prompt:
            image_prompt = f"{layout_preset_rules} {image_design_prompt} {image_custom}".strip()
        return caption, image_prompt

    def _generate_image_bytes(self, image_prompt: str) -> Tuple[bytes, str, str]:
        """
        Generates a 1080x1080 marketing image:
          1) Google Gemini native image generation (`gemini-2.5-flash-image` / `imagen-3.0-generate-002`)
          2) Free fallback via Pollinations.ai if Gemini image quota/model is unavailable on the key.
        """
        api_key = settings.GEMINI_API_KEY
        if api_key:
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

        try:
            seed = int(time.time()) % 999999
            fb_url = (
                f"https://image.pollinations.ai/prompt/{quote(image_prompt[:650])}"
                f"?width=1080&height=1080&nologo=true&seed={seed}"
            )
            r = self._session.get(fb_url, timeout=60)
            if r.status_code == 200 and len(r.content) > 5000:
                mime = r.headers.get("content-type", "image/jpeg").split(";")[0].strip()
                return r.content, mime, "pollinations-fallback"
        except Exception as exc:
            logger.warning("Fallback image generator error: %s", exc)

        raise RuntimeError("Could not generate image via Gemini or fallback provider.")

    def _handle_generation_job(
        self,
        job: Dict[str, Any],
        caption_prompt: str,
        image_design_prompt: str,
    ) -> None:
        post_id = job.get("id")
        caption_hint = str(job.get("caption_hint") or job.get("topic_hint") or "").strip()
        image_hint = str(job.get("image_hint") or "").strip()
        layout_name = str(job.get("layout_preset_name") or "Minimal SaaS Clean")
        layout_rules = str(job.get("layout_preset_rules") or "")
        mode = str(job.get("regenerate_mode") or "").strip().lower()
        if mode not in ("both", "image_only", "caption_only"):
            mode = "image_only" if job.get("regenerate_image_only") else "both"

        try:
            self.last_status = f"GENERATING_POST_{post_id}_{mode.upper()}"
            caption, image_prompt = self._generate_caption_and_image_prompt(
                caption_prompt=caption_prompt,
                image_design_prompt=image_design_prompt,
                layout_preset_name=layout_name,
                layout_preset_rules=layout_rules,
                caption_hint=caption_hint,
                image_hint=image_hint,
                mode=mode,
            )

            payload: Dict[str, Any] = {
                "post_id": post_id,
                "ok": True,
                "vps_key": settings.PONNOSTACK_VPS_KEY,
            }

            if mode in ("both", "caption_only"):
                payload["caption"] = caption

            if mode in ("both", "image_only"):
                img_bytes, mime, provider = self._generate_image_bytes(image_prompt)
                payload["image_prompt"] = image_prompt
                payload["image_base64"] = base64.b64encode(img_bytes).decode("ascii")
                payload["image_mime"] = mime
                payload["provider"] = provider

            r = self._session.post(
                self._api("/api/social/generation-result"),
                json=payload,
                headers=self._headers(),
                timeout=30,
            )
            if r.status_code != 200:
                logger.error("Failed to report generation result for post %s: HTTP %s %s", post_id, r.status_code, r.text[:200])
            else:
                logger.info("Social post #%s generated (%s)", post_id, mode)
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
            caption_prompt = str(data.get("caption_prompt") or data.get("universal_prompt") or "")
            image_design_prompt = str(data.get("image_design_prompt") or data.get("universal_prompt") or "")
            scheduler_service.submit_task(
                self._handle_generation_job,
                gen_job,
                caption_prompt,
                image_design_prompt,
            )

        due_post = data.get("due_post")
        if due_post and not self._busy_pub:
            self._busy_pub = True
            fb_cfg = data.get("fb_config") or {}
            scheduler_service.submit_task(self._handle_publish_job, due_post, fb_cfg)


social_department = SocialDepartment()
