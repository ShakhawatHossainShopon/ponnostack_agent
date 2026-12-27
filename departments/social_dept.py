import threading
import time
from typing import Any, Dict, Tuple
import requests

from core.config import settings
from core.logger import get_logger

logger = get_logger("departments.social_dept")
DEPARTMENT_ID = "social_dept"


class SocialDepartment:
    """
    Dept 2 · Pure Facebook Page Auto-Publisher (No AI):
      Polls AI Workspace for due SCHEDULED posts and publishes photo + caption
      directly to Facebook Graph API. Backend auto-deletes the DB row & image on success.
    """

    def __init__(self) -> None:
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
            if img_resp.status_code == 200 and len(img_resp.content) > 500:
                mime = img_resp.headers.get("content-type", "image/jpeg").split(";")[0].strip()
                ext = "png" if "png" in mime else ("webp" if "webp" in mime else "jpg")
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
            logger.info("Published FB post #%s -> %s (auto-deleted from DB)", post_id, fb_post_id)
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
        if not settings.PONNOSTACK_BASE_URL or self._busy_pub:
            return

        now = time.monotonic()
        if now - self._last_poll_ts < 5.0:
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

        due_post = data.get("due_post")
        if due_post and not self._busy_pub:
            self._busy_pub = True
            fb_cfg = data.get("fb_config") or {}
            scheduler_service.submit_task(self._handle_publish_job, due_post, fb_cfg)


social_department = SocialDepartment()
