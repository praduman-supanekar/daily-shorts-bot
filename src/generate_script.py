"""Generate a gripping 40-52s USA/Global Untold Documentary Short (45s Sweet Spot + Content Sandwich + Seamless Loop + High-RPM Sourcing)."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from src.anti_repetition import RAW_PILLAR_SLUGS, sanitize_title, sanitize_topic
from src.llm_router import call_llm_json
from src.scene_director import direct_scenes_for_script
from src.utils import atomic_write_json, get_logger, safe_read_json

logger = get_logger("script_gen")


def load_used_topics(path: Path) -> list[str]:
    raw = list(safe_read_json(path, {"topics": []}).get("topics", []))
    return [str(t).strip() for t in raw if str(t).strip() and str(t).strip().lower() not in RAW_PILLAR_SLUGS]


def save_used_topic(path: Path, topic: str, title: str = "") -> None:
    clean_topic = sanitize_topic(topic, title=title)
    topics = load_used_topics(path)
    if clean_topic and clean_topic not in topics:
        topics.append(clean_topic)
    atomic_write_json(path, {"topics": topics[-120:]})



def _strip_robotic_outro(script: str) -> str:
    """Remove any leftover robotic 'yes or no and subscribe' / 'comment below' spoken outro."""
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", script.strip()) if s.strip()]
    outro_re = re.compile(r"\b(subscribe|yes or no|comment below|follow for more|thanks for watching)\b", re.IGNORECASE)
    while len(sentences) > 2 and outro_re.search(sentences[-1]):
        sentences.pop()
    return " ".join(sentences).strip()


def _trim_script_words(script: str, max_words: int = 140) -> str:
    clean = re.sub(r"[—–]+", ", ", script.strip())
    words = clean.split()
    if len(words) <= max_words:
        return clean
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", clean) if s.strip()]
    if len(sentences) <= 2:
        return " ".join(words[:max_words]).rstrip(",;:") + "."
    first, last = sentences[0], sentences[-1]
    middle = sentences[1:-1]
    while middle and len(f"{first} {' '.join(middle)} {last}".split()) > max_words:
        middle.pop()
    return f"{first} {' '.join(middle)} {last}".strip()


def generate_short_script(
    config: dict[str, Any],
    used_topics: list[str],
    analytics_feedback: str = "",
    trending_context: str = "",
    ceo_directives_block: str = "",
    banned_stories_block: str = "",
) -> dict[str, Any]:
    if not (os.environ.get("GEMINI_API_KEY", "").strip() or os.environ.get("GROQ_API_KEY", "").strip()):
        raise RuntimeError("Both GEMINI_API_KEY and GROQ_API_KEY are missing.")

    preset_name = config.get("preset", "untold_docs")
    preset = config["presets"].get(preset_name) or next(iter(config["presets"].values()))
    niche_desc = config.get("custom_niche", "").strip() or preset["niche_prompt"]
    language = config.get("language", "English")
    avoid_block = banned_stories_block.strip() or (
        "Previously covered topics (NEVER repeat):\n"
        + ("\n".join(f"- {t}" for t in used_topics[-60:]) if used_topics else "None yet.")
    )
    trend_block = f"\n{trending_context}\n" if trending_context.strip() else ""
    ceo_block = f"\n{ceo_directives_block}\n" if ceo_directives_block.strip() else ""

    prompt = f"""Write ONE jaw-dropping, high-retention 40-52 second USA/Global English YouTube Short mini-documentary script!

Channel Niche & 5 Dominating Pillars:
{niche_desc}

Language: {language}

{analytics_feedback}
{ceo_block}
{trend_block}
{avoid_block}

MANDATORY 2026 US HIGH-RPM & RETENTION BLUEPRINT:
1. 3-SECOND VISUAL/AUDIO THUMBNAIL (Sentence 1 — Viewed vs Swiped Away >75%): Instant visceral hook with an exact year, clock time, number, or life-or-death stake that opens a curiosity gap immediately. NEVER say "Hey guys", "Welcome back", "Did you know", or "Imagine".
2. CONTENT SANDWICH (Mini-Hooks Every 7-10 Seconds): Never let the middle go flat. Every 20-25 words, insert a sharp curiosity reset or contrast pivot (e.g. "Except one detail didn't match.", "Then radar caught something impossible.", "Unless you look at what happened next.").
3. HYPER-SPECIFIC REAL DOCUMENTED FACTS: Include exact year, real US/Global city or agency/institution, real roles/numbers, and the concrete physical or psychological mechanism.
4. HUMAN EDITORIAL SIGNATURE (Anti-AI-Slop): Include 1 sharp, original investigative insight explaining WHY investigators missed this or how it permanently changed modern rules/safety — sound like a real human journalist, NOT a Wikipedia summary.
5. SEAMLESS LOOP ENDING (ZERO OUTRO — APV >100%): NEVER say "Subscribe", "Follow for more", "Thanks for watching", or "Comment below" in the spoken script — outros trigger instant swipe-away! End on a punchy final line that naturally connects back into Sentence 1 so viewers seamlessly rewatch.
6. STRICT 45-SECOND SWEET SPOT LENGTH: 105-132 spoken words ONLY (strictly under 140 words). Crisp, punchy, everyday American English. NO em-dashes (—), en-dashes (–), semicolons, brackets, or emojis in "script".
7. US CURIOSITY-QUESTION TITLE ("title"): Max 58 characters + #Shorts. Must name the specific real-world mystery or stake as a sharp curiosity hook (e.g. "Why Did This 1971 FBI Plane Vanish? #Shorts" or "How One Typo Cost NASA $125 Million #Shorts"). NEVER use generic clickbait like "STOP Falling For This..." and NEVER leak underscores or snake_case pillar names!
8. HIGH-RPM AUTHORITY DESCRIPTION ("description"): Include 1 real documented archive/source/year reference + 1 bonus fact NOT spoken in the video + 1 engaging viewer question + 12-14 US-relevant hashtags.
9. "pinned_comment": 1 short, high-engagement question comment (with 1 emoji) to drive comments without ruining the spoken loop.
10. "tags": 12-15 high-search US/Global YouTube keyword tags (no #).
11. "location_stamp": 2-4 word stamp (e.g. "BOSTON • 1990").
12. "hook_headline": max 7 words matching this exact story.
13. "topic": Specific 3-7 word human-readable story name (e.g. "1990 Gardner Museum Art Heist"), zero underscores.

Return ONLY valid JSON with keys:
"topic", "title", "hook_headline", "location_stamp", "script", "description", "pinned_comment", "tags"
"""

    data = call_llm_json(
        system_prompt="You are an elite Netflix-style US investigative documentary journalist for YouTube Shorts. Return ONLY valid JSON.",
        user_prompt=prompt,
        temperature=0.85,
        max_tokens=4500,
        tag="PanchamDocsScript",
    )

    for key in ["topic", "title", "hook_headline", "script", "description", "tags"]:
        if key not in data or not data[key]:
            raise ValueError(f"LLM response missing required field: {key}")

    data["title"] = sanitize_title(str(data["title"]), fallback_headline=str(data.get("hook_headline", "")))
    data["topic"] = sanitize_topic(str(data["topic"]), title=data["title"])
    data["script"] = _trim_script_words(_strip_robotic_outro(str(data["script"])), max_words=140)
    data["sources"] = ["Documented historical / engineering / psychology case study"]
    data["location_stamp"] = str(data.get("location_stamp", "")).strip()[:28]
    data["scenes"] = direct_scenes_for_script(data["script"], str(data["topic"]))

    desc = str(data["description"]).strip()
    existing_hashes = set(w.lower() for w in desc.split() if w.startswith("#"))
    extra_tags = [f"#{str(t).replace(' ', '').lstrip('#')}" for t in data.get("tags", [])]
    fallback_hashes = ["#Shorts", "#YouTubeShorts", "#UntoldStories", "#TrueStory", "#Documentary", "#PanchamDocs"]
    to_add = [h for h in (extra_tags + fallback_hashes) if h.lower() not in existing_hashes]
    if len(existing_hashes) < 12 and to_add:
        desc = f"{desc}\n\n{' '.join(to_add[: 14 - len(existing_hashes)])}"
    data["description"] = desc
    return data
