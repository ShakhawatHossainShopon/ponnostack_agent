import hashlib
import json
import random
import re
import socket
import threading
import time
import uuid
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Any, Deque, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, quote_plus, unquote, urlparse
import requests
from ai.prompts.lead_qualify import qualify_lead, research_bd_keywords
from core.config import settings
from core.logger import get_logger

logger = get_logger("departments.lead_dept")
DEPARTMENT_ID = "lead_dept"
BDT = timezone(timedelta(hours=6))

_NON_BD_SCRIPT_RE = re.compile(r"[\u0400-\u04ff\u0600-\u06ff\u0e00-\u0e7f\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]")
_DOMAIN_RE = re.compile(r"\b([a-z0-9-]{2,}\.(?:com\.bd|com|net|org|shop|store|bd|clothing|co|online|xyz|biz|info))\b", re.IGNORECASE)
_FOLLOWERS_RE = re.compile(r"([\d,.]+\s*[KkMm]?)\s+followers", re.IGNORECASE)
_CATEGORY_RE = re.compile(r"Page\s*[·•]\s*([^\n|]{2,60})", re.IGNORECASE)

_SOCIAL_OR_INFRA_DOMAINS = (
    "facebook.com", "fb.com", "fbcdn.net", "fbsbx.com", "instagram.com", "cdninstagram.com",
    "youtube.com", "youtu.be", "tiktok.com", "whatsapp.com", "wa.me", "m.me", "t.me",
    "twitter.com", "x.com", "w3.org", "schema.org", "ogp.me", "googleapis.com",
    "gstatic.com", "apple.com", "google.com", "bing.com", "yahoo.com", "daraz.com.bd",
    "bikroy.com", "chaldal.com", "wikipedia.org", "meta.com", "meta.ai", "threads.com",
    "threads.net", "messenger.com", "gmail.com", "outlook.com", "hotmail.com", "live.com",
    "icloud.com", "proton.me", "protonmail.com", "muse.ai",
)
_FOREIGN_CITIES = (
    "kathmandu", "nepal", "kolkata", "mumbai", "delhi", "chennai",
    "karachi", "lahore", "islamabad", "india", "pakistan", "rs ", "inr",
)
_NON_FB_PAGE_PATHS = (
    "/groups/", "/events/", "/marketplace/", "/watch", "/reel/", "/share/",
    "/login", "/help/", "/policies/", "/ads/library", "/photo", "/story.php",
    "/permalink.php", "/posts/", "/hashtag/", "/people/", "/directory/",
)


class LeadDepartment:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._session = requests.Session()

        self.state: str = "IDLE"
        self.batch_id: str = ""
        self.target_limit: int = 50
        self.found_count: int = 0
        self.staged_count: int = 0
        self.skipped_has_website: int = 0
        self.skipped_invalid: int = 0
        self.current_keyword: str = ""
        self.current_source: str = ""
        self.current_step: str = "Ready to hunt BD Facebook Pages (No Website)"
        self._started_ts: Optional[float] = None
        self.timeline: Deque[Dict[str, Any]] = deque(maxlen=60)
        self._pending_batch: Optional[Dict[str, Any]] = None
        self._seen_urls: set[str] = set()

    def _add_timeline(self, step: str, detail: str, keyword: str = "", source: str = "") -> None:
        now_bdt = datetime.now(BDT).strftime("%H:%M:%S")
        with self._lock:
            self.current_step = detail
            self.timeline.appendleft({
                "time_bdt": now_bdt,
                "step": step,
                "keyword": keyword or self.current_keyword,
                "source": source or self.current_source,
                "detail": detail,
            })

    @staticmethod
    def canonicalize_fb_url(url: str) -> Tuple[str, str]:
        """Returns (clean_url, messenger_url) or ('', '') if invalid/non-page."""
        raw = (url or "").strip()
        if not raw:
            return "", ""
        low = raw.lower()
        if not ("facebook.com/" in low or "fb.com/" in low):
            return "", ""
        if any(bad in low for bad in _NON_FB_PAGE_PATHS):
            return "", ""
        try:
            p = urlparse(raw)
            path = (p.path or "").strip("/")
            parts = [seg for seg in path.split("/") if seg]
            while len(parts) > 1 and parts[-1].lower() in ("about", "posts", "photos", "videos", "reviews", "reels", "mentions"):
                parts.pop()
            if not parts:
                return "", ""
            if parts[0].lower() == "p" and len(parts) >= 2:
                id_m = re.search(r"(\d{10,})$", parts[1])
                if id_m:
                    pid = id_m.group(1)
                    return f"https://www.facebook.com/profile.php?id={pid}", f"https://m.me/{pid}"
                return f"https://www.facebook.com/p/{parts[1]}", f"https://m.me/{parts[1]}"
            if parts[0].lower() == "profile.php":
                qs = parse_qs(p.query)
                pid = (qs.get("id") or [""])[0]
                if not pid:
                    return "", ""
                return f"https://www.facebook.com/profile.php?id={pid}", f"https://m.me/{pid}"
            slug = parts[0]
            if slug.lower() in ("pages", "pg", "groups", "events", "ads", "business", "l.php", "sharer.php"):
                return "", ""
            return f"https://www.facebook.com/{slug}", f"https://m.me/{slug}"
        except Exception:
            return "", ""

    @staticmethod
    def clean_page_name(title: str, clean_url: str) -> str:
        name = re.sub(r"\s*[\|\-–•]\s*(Facebook|Instagram).*$", "", (title or "").strip(), flags=re.IGNORECASE).strip()
        if name and name.lower() not in ("facebook", "log in or sign up", "error"):
            return name[:180]
        slug = urlparse(clean_url).path.strip("/").split("/")[-1]
        return re.sub(r"[-_]+", " ", slug).strip()[:180] or "BD Seller Page"

    @staticmethod
    def is_bd_context(text: str) -> bool:
        if _NON_BD_SCRIPT_RE.search(text or ""):
            return False
        low = (text or "").lower()
        if any(fc in low for fc in _FOREIGN_CITIES):
            return False
        return (
            "bangladesh" in low or "dhaka" in low or "chattogram" in low or "chittagong" in low
            or "sylhet" in low or "rajshahi" in low or "khulna" in low or "bd" in low
            or "৳" in (text or "") or "bdt" in low or "taka" in low
            or bool(re.search(r"(?:\+?88)?01[3-9]\d{8}", text or ""))
            or bool(re.search(r"[\u0980-\u09ff]", text or ""))
        )

    @staticmethod
    def _is_external_website(domain_or_url: str) -> Optional[str]:
        low = (domain_or_url or "").strip().lower()
        if not low:
            return None
        host = (urlparse(low).netloc or "").lower() if low.startswith("http") else low.split("/")[0]
        if not host or "." not in host:
            return None
        if any(host == s or host.endswith("." + s) for s in _SOCIAL_OR_INFRA_DOMAINS):
            return None
        return host

    @staticmethod
    def _dns_brand_website(slug: str) -> Optional[str]:
        clean = re.sub(r"[^a-z0-9]", "", (slug or "").lower())
        clean_nobd = re.sub(r"(bd|bangladesh|official|page|shop|store)$", "", clean)
        for base in (clean, clean_nobd):
            if len(base) >= 5:
                for tld in ("com", "com.bd", "shop"):
                    host = f"{base}.{tld}"
                    try:
                        socket.getaddrinfo(host, 80, type=socket.SOCK_STREAM)
                        return host
                    except Exception:
                        continue
        return None

    def _hunt_meta_ads(self, keyword: str, cap: int) -> List[Dict[str, Any]]:
        from playwright.sync_api import sync_playwright
        url = (
            f"https://www.facebook.com/ads/library/?active_status=active&ad_type=all"
            f"&country=BD&q={quote_plus(keyword)}&search_type=keyword_unordered"
        )
        out: List[Dict[str, Any]] = []
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page(locale="en-US", viewport={"width": 1280, "height": 800})
                page.goto(url, timeout=22000, wait_until="networkidle")
                page.wait_for_timeout(2000)
                for _ in range(5):
                    if self._stop_event.is_set():
                        break
                    page.evaluate("window.scrollBy(0, 1500)")
                    page.wait_for_timeout(1000)
                links = page.eval_on_selector_all(
                    "a[href*='facebook.com/']",
                    "els => els.map(e => ({text: (e.innerText || '').trim(), href: e.href || ''}))",
                )
                seen: set[str] = set()
                for item in links:
                    if len(out) >= cap or self._stop_event.is_set():
                        break
                    clean_url, msg_url = self.canonicalize_fb_url(str(item.get("href") or ""))
                    if not clean_url or clean_url.lower() in seen or clean_url.lower() in self._seen_urls:
                        continue
                    name = self.clean_page_name(str(item.get("text") or ""), clean_url)
                    if _NON_BD_SCRIPT_RE.search(name):
                        continue
                    seen.add(clean_url.lower())
                    out.append({
                        "page_name": name,
                        "clean_url": clean_url,
                        "messenger_url": msg_url,
                        "keyword_matched": keyword,
                        "source": "meta_ads",
                        "niche": keyword,
                        "snippet": f"Active Meta Ad Library BD advertiser for '{keyword}'",
                    })
            finally:
                browser.close()
        return out

    def _hunt_fb_search(self, keyword: str, cap: int, city: str = "Dhaka") -> Tuple[List[Dict[str, Any]], int]:
        from ddgs import DDGS
        modifiers = [
            "Bangladesh",
            f'{city} OR BDT OR "inbox" OR "Cash on Delivery"',
            '"order now" OR "017" OR "018" OR "019"',
            f'"{city}" "price" OR "delivery"',
            '"boutique" OR "collection" OR "shop" Bangladesh',
        ]
        random.shuffle(modifiers)
        queries = [f'site:facebook.com "{keyword}" {m}' for m in modifiers[:3]]
        out: List[Dict[str, Any]] = []
        skipped_web = 0
        seen: set[str] = set()
        for q in queries:
            if len(out) >= cap or self._stop_event.is_set():
                break
            rows: List[Dict[str, Any]] = []
            for bk in ("yahoo", "lite", "bing"):
                try:
                    cand = list(DDGS().text(q, backend=bk, max_results=20))
                    http_rows = [r for r in cand if str(r.get("href") or "").startswith("http")]
                    if http_rows:
                        rows = http_rows
                        break
                except Exception:
                    continue
            for r in rows:
                if len(out) >= cap or self._stop_event.is_set():
                    break
                title = str(r.get("title") or "").strip()
                href = str(r.get("href") or "").strip()
                body = str(r.get("body") or "").strip()
                if not self.is_bd_context(f"{title} {body}"):
                    continue
                clean_url, msg_url = self.canonicalize_fb_url(href)
                if not clean_url:
                    if self._is_external_website(href):
                        skipped_web += 1
                    continue
                if clean_url.lower() in seen or clean_url.lower() in self._seen_urls:
                    continue
                seen.add(clean_url.lower())
                out.append({
                    "page_name": self.clean_page_name(title, clean_url),
                    "clean_url": clean_url,
                    "messenger_url": msg_url,
                    "keyword_matched": keyword,
                    "source": "fb_search",
                    "niche": keyword,
                    "snippet": body[:450],
                })
        return out, skipped_web

    def _hunt_google_maps(self, keyword: str, cap: int, city: str = "Dhaka") -> Tuple[List[Dict[str, Any]], int, int]:
        from playwright.sync_api import sync_playwright
        from ddgs import DDGS
        url = f"https://www.google.com/maps/search/{quote_plus(keyword + ' ' + city + ' Bangladesh')}"
        out: List[Dict[str, Any]] = []
        skipped_web = 0
        skipped_inv = 0
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page(locale="en-US", viewport={"width": 1280, "height": 800})
                page.goto(url, timeout=22000, wait_until="domcontentloaded")
                page.wait_for_timeout(3500)
                cards = page.locator("div.Nv2PK")
                count = cards.count()
                for i in range(min(count, 18)):
                    if len(out) >= cap or self._stop_event.is_set():
                        break
                    card = cards.nth(i)
                    try:
                        raw_text = card.inner_text() or ""
                    except Exception:
                        continue
                    lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
                    if not lines:
                        continue
                    biz_name = lines[0][:180]
                    web_href = ""
                    try:
                        wb = card.locator("a[data-value='Website'], a[aria-label*='Website']")
                        if wb.count() > 0:
                            web_href = str(wb.first.get_attribute("href") or "").strip()
                    except Exception:
                        pass

                    clean_url, msg_url = "", ""
                    if web_href:
                        clean_url, msg_url = self.canonicalize_fb_url(web_href)
                        if not clean_url:
                            skipped_web += 1
                            continue
                    else:
                        # No website on Google Maps -> resolve official BD Facebook Page
                        try:
                            fb_rows = list(DDGS().text(f'site:facebook.com "{biz_name}" Bangladesh', backend="yahoo", max_results=3))
                            for fr in fb_rows:
                                cu, mu = self.canonicalize_fb_url(str(fr.get("href") or ""))
                                if cu:
                                    clean_url, msg_url = cu, mu
                                    break
                        except Exception:
                            pass

                    if not clean_url or clean_url.lower() in self._seen_urls:
                        skipped_inv += 1
                        continue
                    clean_snip = re.sub(r"\s+", " ", raw_text)[:350]
                    out.append({
                        "page_name": biz_name,
                        "clean_url": clean_url,
                        "messenger_url": msg_url,
                        "keyword_matched": keyword,
                        "source": "google_maps",
                        "niche": keyword,
                        "snippet": f"Google Maps BD shop (no website): {clean_snip}",
                    })
            finally:
                browser.close()
        return out, skipped_web, skipped_inv

    def _verify_candidates(self, candidates: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Playwright bio/external-link check + DNS check + Gemini qualification."""
        if not candidates:
            return []
        from playwright.sync_api import sync_playwright
        verified: List[Dict[str, Any]] = []
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(locale="en-US")
            try:
                for item in candidates:
                    if self._stop_event.is_set():
                        break
                    cu = item["clean_url"]
                    if cu.lower() in self._seen_urls:
                        continue
                    self._seen_urls.add(cu.lower())

                    detected_web: Optional[str] = None
                    try:
                        resp = page.goto(cu, timeout=14000, wait_until="domcontentloaded")
                        page.wait_for_timeout(1600)
                        if resp and resp.status in (404, 410):
                            with self._lock:
                                self.skipped_invalid += 1
                            continue
                        if "/groups/" in (page.url or "").lower():
                            with self._lock:
                                self.skipped_invalid += 1
                            continue
                        body = (page.inner_text("body") or "")[:3500]
                        low_b = body.lower()
                        if any(m in low_b for m in ("this content isn't available right now", "page isn't available", "public group", "private group")):
                            with self._lock:
                                self.skipped_invalid += 1
                            continue
                        hrefs = page.eval_on_selector_all("a[href]", "els => els.slice(0, 60).map(e => e.href || '')")
                        for h in hrefs:
                            target = h
                            if "l.facebook.com/l.php" in h:
                                qs = parse_qs(urlparse(h).query)
                                target = unquote((qs.get("u") or [""])[0])
                            ext = self._is_external_website(target)
                            if ext:
                                detected_web = ext
                                break
                        intro = body[:1600]
                        if not detected_web:
                            for dom in _DOMAIN_RE.findall(intro):
                                ext = self._is_external_website(dom)
                                if ext:
                                    detected_web = ext
                                    break
                        fol_m = _FOLLOWERS_RE.search(intro)
                        if fol_m:
                            item["followers"] = f"{fol_m.group(1).strip()} followers"
                        cat_m = _CATEGORY_RE.search(intro)
                        if cat_m:
                            item["page_category"] = cat_m.group(1).strip()
                        if intro:
                            item["snippet"] = re.sub(r"\s+", " ", intro)[:450]
                        live_title = self.clean_page_name(page.title() or "", cu)
                        if live_title:
                            item["page_name"] = live_title
                    except Exception:
                        pass

                    if not detected_web:
                        slug = urlparse(cu).path.strip("/").split("/")[-1]
                        detected_web = self._dns_brand_website(slug)

                    if detected_web:
                        with self._lock:
                            self.skipped_has_website += 1
                        continue

                    item["detected_website"] = False
                    q = qualify_lead(item)
                    if q.get("has_website"):
                        with self._lock:
                            self.skipped_has_website += 1
                        continue
                    if not q.get("is_bd_seller"):
                        with self._lock:
                            self.skipped_invalid += 1
                        continue

                    verified.append({
                        "batch_id": self.batch_id,
                        "page_name": q["page_name"],
                        "clean_url": cu,
                        "messenger_url": item["messenger_url"],
                        "keyword_matched": item["keyword_matched"],
                        "source": item["source"],
                        "niche": q["niche"],
                        "ai_reason": q["ai_reason"],
                    })
            finally:
                browser.close()
        return verified

    def _post_json(self, url: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        headers = {"Content-Type": "application/json", "User-Agent": "PonnoStackAgent/1.1"}
        if settings.PONNOSTACK_VPS_KEY:
            headers["X-VPS-Key"] = settings.PONNOSTACK_VPS_KEY
        try:
            r = self._session.post(url, json=payload, headers=headers, timeout=10)
            return r.json() if r.headers.get("content-type", "").startswith("application/json") else {"ok": r.status_code == 200}
        except Exception as exc:
            logger.debug("POST %s failed: %s", url, exc)
            return {"ok": False, "error": str(exc)}

    def _sync_progress_remote(self) -> None:
        if self._stop_event.is_set():
            return
        url = f"{settings.PONNOSTACK_BASE_URL}/api/leads/hunt-progress"
        self._post_json(url, self.get_status())

    def prepare_batch(self, keywords: List[str], limit: int, sources: List[str], stage_url: Optional[str] = None, batch_id: Optional[str] = None) -> str:
        bid = batch_id or f"batch_{datetime.now(BDT).strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
        clean_sources = [s for s in sources if s in ("meta_ads", "fb_search", "google_maps")] or ["meta_ads", "fb_search", "google_maps"]
        with self._lock:
            self._stop_event.clear()
            self.batch_id = bid
            self.target_limit = max(1, min(int(limit or 50), 100))
            self.found_count = 0
            self.staged_count = 0
            self.skipped_has_website = 0
            self.skipped_invalid = 0
            self.state = "HUNTING"
            self.current_keyword = keywords[0] if keywords else ""
            self.current_source = clean_sources[0]
            self._started_ts = time.time()
            self.timeline.clear()
            self._seen_urls.clear()
            self._pending_batch = {
                "batch_id": bid,
                "keywords": keywords[:5],
                "limit": self.target_limit,
                "sources": clean_sources,
                "stage_url": (stage_url or settings.PONNOSTACK_LEAD_STAGE_URL).strip(),
            }
        self._add_timeline("START", f"Hunt queued: {len(keywords[:5])} keywords, target={self.target_limit}")
        return bid

    def run_batch(self, batch_id: str) -> None:
        cfg = self._pending_batch
        if not cfg or cfg["batch_id"] != batch_id:
            return
        keywords: List[str] = cfg["keywords"]
        sources: List[str] = cfg["sources"]
        stage_url: str = cfg["stage_url"]
        limit: int = cfg["limit"]

        try:
            # Seed already-known URLs from PonnoStack DB so repeated keywords only return fresh unique leads
            try:
                kr = self._session.get(f"{settings.PONNOSTACK_BASE_URL}/api/leads/known-urls", timeout=5.0)
                if kr.status_code == 200:
                    known = ((kr.json().get("data") or {}).get("urls")) or []
                    with self._lock:
                        for u in known:
                            if u:
                                self._seen_urls.add(str(u).strip().lower())
            except Exception:
                pass

            cities = ["Dhaka", "Chattogram", "Sylhet", "Gazipur", "Narayanganj", "Rajshahi", "Khulna", "Cumilla"]
            random.shuffle(cities)
            cities = cities[:4]
            for round_idx in range(len(cities)):
                if self._stop_event.is_set() or self.found_count >= limit:
                    break
                city = cities[round_idx]
                for kw in keywords:
                    if self._stop_event.is_set() or self.found_count >= limit:
                        break
                    for src in sources:
                        if self._stop_event.is_set() or self.found_count >= limit:
                            break
                        if round_idx > 0 and src == "meta_ads":
                            continue  # Meta Ad Library is country=BD wide; already scanned in Round 1
                        with self._lock:
                            self.state = "HUNTING"
                            self.current_keyword = kw
                            self.current_source = src
                        self._add_timeline("HUNTING", f"[Round {round_idx + 1}/{len(cities)} · {city}] Scanning {src} for '{kw}'...", kw, src)
                        self._sync_progress_remote()

                        need = min(20, max(6, (limit - self.found_count) * 2))
                        cands: List[Dict[str, Any]] = []
                        if src == "meta_ads":
                            cands = self._hunt_meta_ads(kw, need)
                        elif src == "fb_search":
                            cands, sw = self._hunt_fb_search(kw, need, city=city)
                            with self._lock:
                                self.skipped_has_website += sw
                        elif src == "google_maps":
                            cands, sw, si = self._hunt_google_maps(kw, need, city=city)
                            with self._lock:
                                self.skipped_has_website += sw
                                self.skipped_invalid += si

                        if not cands or self._stop_event.is_set():
                            continue

                        with self._lock:
                            self.state = "VERIFYING"
                        if not self._stop_event.is_set():
                            self._add_timeline("VERIFYING", f"Verifying {len(cands)} candidates (No-Website + Gemini)...", kw, src)
                            self._sync_progress_remote()
                        verified = self._verify_candidates(cands)

                        if verified and not self._stop_event.is_set():
                            trim = verified[: max(0, limit - self.found_count)]
                            with self._lock:
                                self.state = "STAGING"
                                self.found_count += len(trim)
                            res = self._post_json(stage_url, {"batch_id": batch_id, "leads": trim})
                            inserted = int(((res.get("data") or {}).get("inserted")) or res.get("inserted") or len(trim))
                            with self._lock:
                                self.staged_count += inserted
                            self._add_timeline("STAGED", f"Staged {inserted} verified BD FB pages for '{kw}' ({src})", kw, src)
                            self._sync_progress_remote()

            if self._stop_event.is_set():
                with self._lock:
                    self.state = "IDLE"
                    self.batch_id = ""
                    self.found_count = 0
                    self.staged_count = 0
                    self.skipped_has_website = 0
                    self.skipped_invalid = 0
                    self.current_keyword = ""
                    self.current_source = ""
                    self.current_step = "Ready to hunt BD Facebook Pages (No Website)"
                    self.timeline.clear()
                return
            with self._lock:
                self.state = "COMPLETED"
            self._add_timeline("COMPLETED", f"Finished: {self.found_count} found, {self.staged_count} staged, {self.skipped_has_website} skipped (website)")
            self._sync_progress_remote()
        except Exception as exc:
            logger.exception("Lead batch %s error: %s", batch_id, exc)
            with self._lock:
                self.state = "ERROR"
            self._add_timeline("ERROR", str(exc)[:180])
            self._sync_progress_remote()

    def stop_hunt(self) -> Dict[str, Any]:
        self._stop_event.set()
        with self._lock:
            if self.state in ("HUNTING", "VERIFYING", "STAGING"):
                self.state = "STOPPED"
        self._add_timeline("STOPPED", "Hunt stopped by user")
        self._sync_progress_remote()
        return self.get_status()

    def poll_remote_jobs(self) -> None:
        """Called by SyncService every few seconds to pick up PENDING jobs from PonnoStack UI."""
        try:
            url = f"{settings.PONNOSTACK_BASE_URL}/api/leads/hunt-status"
            r = self._session.get(url, timeout=4.0)
            if r.status_code != 200:
                return
            body = r.json()
            job = ((body.get("data") or {}).get("job")) if isinstance(body, dict) else None
            if not isinstance(job, dict):
                jstat, jbid = "", ""
            else:
                jstat = str(job.get("status") or "").upper()
                jbid = str(job.get("batch_id") or "")
            if (not isinstance(job, dict)) or (jstat == "STOPPED" and jbid == self.batch_id):
                if self.state in ("HUNTING", "VERIFYING", "STAGING"):
                    self._stop_event.set()
                    with self._lock:
                        self.state = "IDLE"
                        self.batch_id = ""
                        self.found_count = 0
                        self.staged_count = 0
                        self.skipped_has_website = 0
                        self.skipped_invalid = 0
                        self.current_keyword = ""
                        self.current_source = ""
                        self.current_step = "Ready to hunt BD Facebook Pages (No Website)"
                        self.timeline.clear()
                return
            if jstat == "PENDING" and self.state in ("IDLE", "COMPLETED", "STOPPED", "ERROR"):
                kws = job.get("keywords") or []
                srcs = job.get("sources") or ["meta_ads", "fb_search", "google_maps"]
                if srcs == ["keyword_research"]:
                    topic = kws[0] if kws else ""
                    self.batch_id = jbid
                    self.state = "HUNTING"
                    self.current_keyword = topic or "BD F-Commerce"
                    self.current_source = "gemini_research"
                    self.timeline.clear()
                    self._add_timeline("RESEARCH", f"Gemini researching tagged keywords for '{self.current_keyword}'...")
                    self._sync_progress_remote()
                    suggestions = research_bd_keywords(topic, "all", count=12)
                    self.state = "COMPLETED"
                    self.found_count = len(suggestions)
                    self.staged_count = len(suggestions)
                    with self._lock:
                        self.timeline.appendleft({
                            "time_bdt": datetime.now(BDT).strftime("%H:%M:%S"),
                            "step": "KEYWORDS_READY",
                            "keyword": self.current_keyword,
                            "source": "gemini_research",
                            "detail": f"Researched {len(suggestions)} tagged keywords",
                            "keywords": suggestions,
                        })
                    self._sync_progress_remote()
                    self.state = "IDLE"
                    return
                lim = int(job.get("target_limit") or 50)
                if kws:
                    from services.scheduler_service import scheduler_service
                    self.prepare_batch(
                        keywords=kws,
                        limit=lim,
                        sources=srcs,
                        stage_url=f"{settings.PONNOSTACK_BASE_URL}/api/leads/stage",
                        batch_id=jbid,
                    )
                    scheduler_service.submit_task(self.run_batch, jbid)
        except Exception:
            pass

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            elapsed = int(time.time() - self._started_ts) if self._started_ts and self.state in ("HUNTING", "VERIFYING", "STAGING") else 0
            avg_sec = round(elapsed / self.found_count, 1) if (self.found_count > 0 and elapsed > 0) else 14.0
            remaining = max(0, self.target_limit - self.found_count)
            eta_sec = int(remaining * avg_sec) if self.state in ("HUNTING", "VERIFYING", "STAGING") else 0
            return {
                "batch_id": self.batch_id,
                "state": self.state,
                "status": self.state,
                "target_limit": self.target_limit,
                "found_count": self.found_count,
                "staged_count": self.staged_count,
                "skipped_has_website": self.skipped_has_website,
                "skipped_invalid": self.skipped_invalid,
                "current_keyword": self.current_keyword,
                "current_source": self.current_source,
                "current_step": self.current_step,
                "elapsed_sec": elapsed,
                "avg_sec_per_lead": avg_sec,
                "eta_seconds": eta_sec,
                "timeline": list(self.timeline),
            }


lead_department = LeadDepartment()
