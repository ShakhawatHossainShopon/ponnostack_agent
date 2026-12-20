import json
import re
from typing import Any, Dict
from ai.llm_router import llm_router

SYSTEM_PROMPT = """You are a B2B Lead Verifier for PonnoStack (a 200 BDT/month e-commerce website builder in Bangladesh for Facebook F-commerce sellers).
Analyze the Facebook Page candidate below and return ONLY valid JSON with these exact keys:
{
  "is_bd_seller": boolean,
  "has_website": boolean,
  "page_name": "Clean Business Page Name",
  "niche": "Short niche e.g. Saree & Fashion, Cosmetics, Gadgets, Organic Food",
  "ai_reason": "1 concise sentence confirming why this is an active BD seller on Facebook with NO standalone website (or why rejected)"
}
Rules:
- Set is_bd_seller=true ONLY if this is an active Bangladesh product seller / local shop / F-commerce page matching the keyword (NOT news, blog, meme, personal profile, restaurant, or foreign business).
- Set has_website=true if any standalone e-commerce/business website (.com, .com.bd, .shop, .store, etc.) is mentioned or detected."""


def _rule_based_fallback(lead: Dict[str, Any]) -> Dict[str, Any]:
    fb = str(lead.get("clean_url") or "").strip()
    has_web = bool(lead.get("detected_website"))
    page_name = str(lead.get("page_name") or "BD Seller Page")[:180]
    niche = str(lead.get("niche") or lead.get("keyword_matched") or "F-Commerce")[:100]
    if not fb or has_web:
        return {
            "is_bd_seller": False,
            "has_website": has_web,
            "page_name": page_name,
            "niche": niche,
            "ai_reason": "Standalone website detected or invalid Facebook Page.",
        }
    return {
        "is_bd_seller": True,
        "has_website": False,
        "page_name": page_name,
        "niche": niche,
        "ai_reason": f"Active Bangladesh {niche} Facebook seller page with no standalone website detected.",
    }


def qualify_lead(lead: Dict[str, Any]) -> Dict[str, Any]:
    prompt = (
        f"{SYSTEM_PROMPT}\n\n"
        f"Keyword: {lead.get('keyword_matched', '')}\n"
        f"Source: {lead.get('source', '')}\n"
        f"Page Name: {lead.get('page_name', '')}\n"
        f"Facebook URL: {lead.get('clean_url', '')}\n"
        f"Followers: {lead.get('followers', '')}\n"
        f"Category: {lead.get('page_category', '')}\n"
        f"Bio/Snippet: {str(lead.get('snippet', ''))[:500]}\n"
    )
    res = llm_router.invoke(prompt)
    if res.get("ok") and res.get("response"):
        raw = str(res["response"]).strip()
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.IGNORECASE).strip()
        m = re.search(r"\{[\s\S]*\}", raw)
        if m:
            try:
                parsed = json.loads(m.group(0))
                return {
                    "is_bd_seller": bool(parsed.get("is_bd_seller", True)),
                    "has_website": bool(parsed.get("has_website", False)),
                    "page_name": str(parsed.get("page_name") or lead.get("page_name") or "")[:180],
                    "niche": str(parsed.get("niche") or lead.get("keyword_matched") or "F-Commerce")[:100],
                    "ai_reason": str(parsed.get("ai_reason") or "Verified BD Facebook seller without website.")[:450],
                }
            except Exception:
                pass
    return _rule_based_fallback(lead)


def research_bd_keywords(topic: str, method_type: str = "all", count: int = 12) -> list:
    prompt = (
        "You are a Bangladesh F-commerce & SME market researcher for PonnoStack.\n"
        f"Generate {count} high-converting search keywords (mix of Bangla and English) to find active Bangladesh product sellers on Facebook who do NOT have a website.\n"
        f"Topic/Niche: {topic or 'Popular Bangladesh E-commerce / F-commerce products'}\n"
        "Tag each keyword with the best discovery source: \"meta_ads\" (ad copy/CTA phrases), \"fb_search\" (FB shop/niche phrases), or \"google_maps\" (local shop/market phrases).\n"
        "Return ONLY a JSON array of objects: [{\"keyword\": \"ক্যাশ অন ডেলিভারি শাড়ী\", \"method_type\": \"meta_ads\"}, ...]."
    )
    res = llm_router.invoke(prompt)
    valid_methods = ("meta_ads", "fb_search", "google_maps")
    if res.get("ok") and res.get("response"):
        raw = str(res["response"]).strip()
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.IGNORECASE).strip()
        m = re.search(r"\[[\s\S]*\]", raw)
        if m:
            try:
                arr = json.loads(m.group(0))
                if isinstance(arr, list):
                    out = []
                    for x in arr:
                        if isinstance(x, dict) and str(x.get("keyword") or "").strip():
                            mt = str(x.get("method_type") or "meta_ads").strip()
                            if mt not in valid_methods:
                                mt = "meta_ads"
                            out.append({"keyword": str(x["keyword"]).strip()[:120], "method_type": mt})
                        elif isinstance(x, str) and x.strip():
                            out.append({"keyword": x.strip()[:120], "method_type": "meta_ads"})
                    if out:
                        return out[:count]
            except Exception:
                pass
    return [
        {"keyword": "ক্যাশ অন ডেলিভারি", "method_type": "meta_ads"},
        {"keyword": "অর্ডার করতে ইনবক্সে মেসেজ দিন", "method_type": "meta_ads"},
        {"keyword": "সারা বাংলাদেশে হোম ডেলিভারি", "method_type": "meta_ads"},
        {"keyword": "পাঞ্জাবি কালেকশন ঢাকা", "method_type": "fb_search"},
        {"keyword": "স্কিনকেয়ার প্রোডাক্টস বিডি", "method_type": "fb_search"},
        {"keyword": "লেডিস বুটিক অনলাইন শপ", "method_type": "fb_search"},
        {"keyword": "saree shop dhaka", "method_type": "google_maps"},
        {"keyword": "cosmetics store chattogram", "method_type": "google_maps"},
    ]
