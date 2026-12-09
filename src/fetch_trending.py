"""USA Trending Documentary Intelligence + Daily Viral Ideas + SEO Tags & Hashtags Agent (100% ₹0, Gemini/Groq Router + Title Sanitizer)."""

from __future__ import annotations

import email.utils
import html
import os
import re
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.anti_repetition import HARD_COOLDOWN_ENTITIES, sanitize_title, validate_title_clean
from src.llm_router import call_llm_json
from src.utils import atomic_write_json, get_logger

logger = get_logger("usa_trend_agent")

# Live USA Google News RSS feeds mapped to @PanchamDocs's 5 Dominating Documentary Pillars
CATEGORY_FEEDS: dict[str, list[str]] = {
    "genius_heists_escapes": [
        "https://news.google.com/rss/search?q=(museum+heist+OR+vault+robbery+OR+prison+escape+OR+stolen+art+recovered)+when:14d&hl=en-US&gl=US&ceid=US:en",
    ],
    "real_survival_miracles": [
        "https://news.google.com/rss/search?q=(miracle+survival+OR+rescued+at+sea+OR+survived+plane+crash+OR+lost+hiker+found+alive)+when:14d&hl=en-US&gl=US&ceid=US:en",
    ],
    "historical_mysteries_treasures": [
        "https://news.google.com/rss/search?q=(lost+shipwreck+found+OR+sunken+treasure+OR+ancient+mystery+solved+OR+declassified+files)+when:14d&hl=en-US&gl=US&ceid=US:en",
    ],
    "fbi_psychology_power": [
        "https://news.google.com/rss/search?q=(FBI+negotiator+OR+interrogation+psychology+OR+body+language+FBI+OR+social+engineering+heist)+when:14d&hl=en-US&gl=US&ceid=US:en",
    ],
    "mega_engineering_disasters": [
        "https://news.google.com/rss/search?q=(NTSB+investigation+OR+bridge+collapse+cause+OR+aviation+incident+flaw+OR+engineering+failure+discovery)+when:14d&hl=en-US&gl=US&ceid=US:en",
    ],
}

USA_GOOGLE_TRENDS_RSS = "https://trends.google.com/trending/rss?geo=US"

CREDIBLE_PUBLISHERS = {
    "reuters": 3.0,
    "associated press": 3.0,
    "ap news": 3.0,
    "smithsonian": 3.2,
    "national geographic": 3.2,
    "bbc": 2.9,
    "new york times": 2.8,
    "washington post": 2.7,
    "wall street journal": 2.7,
    "npr": 2.8,
    "pbs": 2.8,
    "cbs news": 2.5,
    "nbc news": 2.5,
    "abc news": 2.5,
    "cnn": 2.4,
    "usa today": 2.4,
    "the guardian": 2.6,
    "popular mechanics": 2.8,
    "scientific american": 2.9,
    "history": 2.8,
}

HIGH_INTEREST_KEYWORDS = {
    "heist", "stolen", "escape", "vault", "survived", "miracle", "rescued", "shipwreck",
    "treasure", "mystery", "declassified", "fbi", "ntsb", "collapse", "flaw", "million",
    "billion", "century", "ancient", "secret", "discovered", "unsolved", "survivor",
}


def parse_rss_items(xml_bytes: bytes, limit: int = 12) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    root = ET.fromstring(xml_bytes)
    for item in root.findall(".//item"):
        title_el = item.find("title")
        link_el = item.find("link")
        pub_el = item.find("pubDate")
        source_el = item.find("source")

        if title_el is None or not title_el.text:
            continue
        raw_title = html.unescape(title_el.text).strip()
        publisher = ""
        if source_el is not None and source_el.text:
            publisher = html.unescape(source_el.text).strip()
        elif " - " in raw_title:
            publisher = raw_title.rsplit(" - ", 1)[-1].strip()

        clean_title = re.sub(r"\s+-\s+[^-]+$", "", raw_title).strip()
        if len(clean_title) < 12:
            continue

        link = (link_el.text or "").strip() if link_el is not None else ""
        pub_dt = None
        if pub_el is not None and pub_el.text:
            try:
                pub_dt = email.utils.parsedate_to_datetime(pub_el.text.strip())
                if pub_dt.tzinfo is None:
                    pub_dt = pub_dt.replace(tzinfo=timezone.utc)
            except Exception:
                pub_dt = None

        items.append(
            {
                "title": clean_title,
                "publisher": publisher or "USA News",
                "url": link,
                "published_at": pub_dt.isoformat() if pub_dt else "",
                "pub_dt": pub_dt,
            }
        )
        if len(items) >= limit:
            break
    return items


def score_topic_item(item: dict[str, Any], now_utc: datetime | None = None) -> float:
    now = now_utc or datetime.now(timezone.utc)
    title_l = item["title"].lower()
    pub_l = item.get("publisher", "").lower()

    cred = 1.0
    for name, weight in CREDIBLE_PUBLISHERS.items():
        if name in pub_l:
            cred = weight
            break

    words = set(re.findall(r"[a-z\-]{3,}", title_l))
    kw_hits = len(words & HIGH_INTEREST_KEYWORDS)
    has_number = 1.5 if re.search(r"(\$\d+|\d+\s*(million|billion|years|feet|miles|days|hours))", title_l) else 0.0

    freshness = 1.0
    pub_dt = item.get("pub_dt")
    if isinstance(pub_dt, datetime):
        age_hours = max(0.0, (now - pub_dt).total_seconds() / 3600.0)
        if age_hours <= 48:
            freshness = 3.0
        elif age_hours <= 120:
            freshness = 2.2
        elif age_hours <= 240:
            freshness = 1.5
        else:
            freshness = 0.8

    return round(cred * 1.5 + kw_hits * 1.3 + has_number + freshness, 2)


def is_duplicate_topic(title: str, used_topics: list[str]) -> bool:
    title_l = (title or "").lower()
    if any(ent in title_l for ent in HARD_COOLDOWN_ENTITIES):
        return True
    used_lower = " ".join(used_topics[-80:]).lower()
    stop = {
        "after", "about", "their", "with", "from", "that", "this", "have", "will",
        "more", "what", "your", "story", "history", "world", "found", "years",
    }
    words = [w for w in re.findall(r"[a-z]{4,}", title_l) if w not in stop]
    if not words:
        return False
    overlap = sum(1 for w in words if w in used_lower)
    return overlap >= 2


def fetch_usa_google_trends(limit: int = 10) -> list[str]:
    """Fetch live USA Google Trends search terms (free RSS, zero API key)."""
    try:
        req = urllib.request.Request(
            USA_GOOGLE_TRENDS_RSS,
            headers={"User-Agent": "Mozilla/5.0 (compatible; PanchamDocsBot/16.0)"},
        )
        with urllib.request.urlopen(req, timeout=12) as resp:
            root = ET.fromstring(resp.read())
        terms: list[str] = []
        for item in root.findall(".//item"):
            t = item.find("title")
            if t is not None and t.text:
                clean = html.unescape(t.text).strip()
                if clean and clean not in terms:
                    terms.append(clean)
            if len(terms) >= limit:
                break
        return terms
    except Exception as exc:
        logger.warning("USA Google Trends RSS skipped: %s", exc)
        return []


def fetch_trending_items(
    used_topics: list[str],
    category: str | None = None,
    max_items: int = 6,
) -> list[dict[str, Any]]:
    feed_urls: list[str] = []
    if category and category in CATEGORY_FEEDS:
        feed_urls.extend(CATEGORY_FEEDS[category])
    for cat, urls in CATEGORY_FEEDS.items():
        if cat != category:
            feed_urls.extend(urls)

    candidates: list[dict[str, Any]] = []
    seen_titles: set[str] = set()
    now_utc = datetime.now(timezone.utc)

    for idx, url in enumerate(feed_urls[:3]):
        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "Mozilla/5.0 (compatible; PanchamDocsBot/16.0)"},
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                xml_bytes = resp.read()
            for item in parse_rss_items(xml_bytes, limit=10):
                key = item["title"].lower()
                if key in seen_titles or is_duplicate_topic(item["title"], used_topics):
                    continue
                seen_titles.add(key)
                score = score_topic_item(item, now_utc=now_utc)
                if category and idx == 0:
                    score = round(score + 2.0, 2)
                item["score"] = score
                item.pop("pub_dt", None)
                candidates.append(item)
        except Exception as exc:
            logger.warning("USA News RSS skipped (%s): %s", url[:60], exc)

    candidates.sort(key=lambda x: x["score"], reverse=True)
    return candidates[:max_items]


def fetch_trending_headlines(
    used_topics: list[str],
    max_items: int = 6,
    category: str | None = None,
    ideas_save_path: Path | None = None,
) -> str:
    """USA Trend & Ideas Agent: gathers live USA news + Google Trends, saves daily ideas, returns script context."""
    items = fetch_trending_items(used_topics=used_topics, category=category, max_items=max_items)
    us_trends = fetch_usa_google_trends(limit=8)

    if ideas_save_path is not None:
        atomic_write_json(
            ideas_save_path,
            {
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "target_pillar": category or "all_5_documentary",
                "usa_google_trends_now": us_trends,
                "top_usa_documentary_leads": [
                    {"title": it["title"], "publisher": it.get("publisher", ""), "score": it.get("score", 0), "url": it.get("url", "")}
                    for it in items
                ],
            },
            create_backup=False,
        )

    if not items and not us_trends:
        return ""

    lines = [
        "LIVE USA TRENDING DOCUMENTARY LEADS & SEARCH SIGNALS (Use ONE verified real-world story below if it fits a gripping 60-90s documentary Short, OR pick a closely related famous documented case that rides this exact USA viewer curiosity — NEVER fabricate facts):"
    ]
    for it in items:
        src_part = f" [{it['publisher']}]" if it.get("publisher") else ""
        lines.append(f"  * (score={it['score']}) {it['title']}{src_part}")
    if us_trends:
        lines.append(f"  * Active USA Google Search Pulse right now: {', '.join(us_trends[:6])}")
    return "\n".join(lines)


def _seo_llm_json(prompt: str) -> dict[str, Any] | None:
    if not (os.environ.get("GEMINI_API_KEY", "").strip() or os.environ.get("GROQ_API_KEY", "").strip()):
        return None
    try:
        return call_llm_json(
            system_prompt="You are a USA YouTube Shorts Viral SEO & Hashtag Specialist. Return ONLY valid JSON.",
            user_prompt=prompt,
            temperature=0.45,
            max_tokens=1600,
            tag="usa_seo_agent",
        )
    except Exception as exc:
        logger.warning("[USA-SEO-Agent] LLM skipped safely: %s", exc)
        return None


def optimize_viral_tags_and_hashtags(
    meta: dict[str, Any],
    pillar: str = "untold_docs",
    trending_context: str = "",
) -> dict[str, Any]:
    """Dedicated Viral SEO Agent: upgrades Title, 15 USA Search Tags, and 12-15 Targeted Hashtags with Title Sanitizer."""
    human_pillar = (pillar or "untold_docs").replace("_", " ").title()
    prompt = f"""Optimize this USA/Global YouTube Short's metadata for maximum Shorts feed reach & search discovery!

PILLAR: {human_pillar}
CURRENT TITLE: {meta.get('title', '')}
TOPIC: {meta.get('topic', '')}
SCRIPT:
{str(meta.get('script', ''))[:900]}

USA TRENDING CONTEXT:
{trending_context[:500]}

RULES:
1. "title": High-CTR curiosity-gap title (max 62 chars + " #Shorts" at the end). NO clickbait lies. NEVER use underscores or snake_case slugs.
2. "tags": Exactly 15 high-search USA YouTube keyword tags (mix of specific story keywords, documentary terms, and Shorts discovery tags; NO # symbol).
3. "hashtags": Exactly 12-14 targeted hashtags starting with # (always include #Shorts, #YouTubeShorts, #TrueStory, #Documentary, #PanchamDocs + 7-9 exact topic/pillar hashtags).
4. "hook_description": 2 punchy sentences summarizing the suspense + 1 comment question (NO hashtags here, we append them cleanly).

Return ONLY valid JSON:
{{"title": "...", "tags": ["..."], "hashtags": ["#Shorts", "..."], "hook_description": "..."}}"""

    seo = _seo_llm_json(prompt)
    if not seo:
        meta["title"] = sanitize_title(str(meta.get("title", "")), fallback_headline=str(meta.get("hook_headline", "")))
        return meta

    new_title = sanitize_title(str(seo.get("title", "")), fallback_headline=str(meta.get("title", "")))
    ok, reason = validate_title_clean(new_title)
    if ok:
        meta["title"] = new_title
    else:
        logger.warning("[USA-SEO-Agent] Rejected unclean SEO title (%s): %s", reason, new_title)
        meta["title"] = sanitize_title(str(meta.get("title", "")), fallback_headline=str(meta.get("hook_headline", "")))

    raw_tags = [str(t).strip().lstrip("#") for t in (seo.get("tags") or []) if str(t).strip()]
    if len(raw_tags) >= 8:
        meta["tags"] = list(dict.fromkeys(raw_tags))[:15]

    raw_hashes = [
        (h if h.startswith("#") else f"#{h}").replace(" ", "")
        for h in (seo.get("hashtags") or [])
        if str(h).strip()
    ]
    core_hashes = ["#Shorts", "#YouTubeShorts", "#TrueStory", "#Documentary", "#UntoldStories", "#PanchamDocs"]
    merged_hashes = list(dict.fromkeys(raw_hashes + core_hashes))[:14]

    hook_desc = str(seo.get("hook_description", "")).strip()
    if hook_desc:
        meta["description"] = f"{hook_desc}\n\n{' '.join(merged_hashes)}"
    else:
        base_desc = re.sub(r"(#\w+\s*)+$", "", str(meta.get("description", "")).strip()).strip()
        meta["description"] = f"{base_desc}\n\n{' '.join(merged_hashes)}"

    logger.info(
        "[USA-SEO-Agent] Upgraded Title='%s' | %d tags | %d hashtags",
        meta["title"],
        len(meta.get("tags", [])),
        len(merged_hashes),
    )
    return meta
