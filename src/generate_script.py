"""Generate a gripping 60-90s Untold Documentary Short (Gemini Primary -> Groq Auto-Fallback) + Anti-Repetition + Human Editorial Signature."""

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


def _trim_script_words(script: str, max_words: int = 215) -> str:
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

    prompt = f"""Write ONE jaw-dropping, cinematic 60-90 second USA/Global YouTube Short mini-documentary script!

Channel Niche & 5 Dominating Pillars:
{niche_desc}

Language: {language}

{analytics_feedback}
{ceo_block}
{trend_block}
{avoid_block}

MANDATORY KALLAWAY SHORT-FORM + ANTI-AI-SLOP AUTHORSHIP RULES:
1. FOUR S's HOOK (Sentence 1 — Subject, Stakes, Simple, Superclear): Instant 2-second visceral hook with exact date, clock time, number, or life-or-death stake. NEVER say "Hey guys", "Welcome back", or "Imagine".
2. LOCK-IN ZONE (Sentences 2-3): Immediately build proof, contrast common belief, or double down on the stake so viewers think "I have to hear how this ends."
3. BODY BLOCK 1 (Dopamine Hit #1): Hyper-specific real documented facts — exact year, city/facility, real names/roles, and physical mechanism.
4. 20-25 SECOND REHOOK (Attention Reset): Mid-way through the script, insert 1 clean contrast/curiosity pivot sentence to reset attention.
5. BODY BLOCK 2 (Dopamine Hit #2): Deliver the second jaw-dropping twist or hidden resolution.
6. HUMAN EDITORIAL SIGNATURE (Anti-AI-Slop Authorship): Include 1 sharp, original investigative takeaway explaining WHY investigators missed this detail or how it permanently changed modern rules/safety — sound like a real human documentary journalist, NOT a dry Wikipedia summary.
7. DIRECT 1-LINE CTA (NO slow closing summary): Jump straight into a fresh, effortless topic-specific question (easy yes/no or 1-word answer) + natural subscribe trigger (lowercase natural speech, NO ALL-CAPS).
8. STRICT LENGTH: 165-198 spoken words ONLY. Simple everyday words, clear sentence-to-sentence logic. NO em-dashes (—), en-dashes (–), semicolons, brackets, or emojis.
9. CAPTIONS THAT CONVERT ("description"): Add 1 bonus documented fact NOT spoken in the video + engaging question + 12-15 hashtags.
10. "pinned_comment": 1 short, high-engagement question comment (with 1 emoji) to post immediately after upload.
11. "tags": 12-15 high-search YouTube keyword tags (no #).
12. "location_stamp": 2-4 word stamp (e.g. "BOSTON • 1990").
13. "hook_headline": max 7 words matching this exact story.
14. CLEAN TOPIC & TITLE RULE: "topic" MUST be a specific 3-7 word human-readable story name (e.g. "1990 Gardner Museum Art Heist"). NEVER put underscores or snake_case pillar names like "real_survival_miracles" or "fbi_psychology_power" in "topic" or "title"!

Return ONLY valid JSON with keys:
"topic", "title", "hook_headline", "location_stamp", "script", "description", "pinned_comment", "tags"
"""

    data = call_llm_json(
        system_prompt="You are an elite Netflix-style investigative documentary journalist for YouTube Shorts. Return ONLY valid JSON.",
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
    data["script"] = _trim_script_words(str(data["script"]), max_words=215)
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
