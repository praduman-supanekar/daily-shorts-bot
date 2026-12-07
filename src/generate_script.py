"""Generate a gripping 60-90s Untold Documentary Short (Gemini Primary -> Groq Auto-Fallback) + Scene Director."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from src.llm_router import call_llm_json
from src.scene_director import direct_scenes_for_script
from src.utils import atomic_write_json, get_logger, safe_read_json

logger = get_logger("script_gen")


_BANNED_YESNO_RE = re.compile(r"(?:comment\s+)?(?:yes\s*(?:or|/|,)\s*no(?:\s+and\s+subscribe)?[?!.]*)", re.IGNORECASE)
def _strip_yesno(text: str) -> str:
    s = _BANNED_YESNO_RE.sub("", str(text or "")).strip()
    return re.sub(r"\s{2,}", " ", s).strip(" ,")

def load_used_topics(path: Path) -> list[str]:
    return list(safe_read_json(path, {"topics": []}).get("topics", []))


def save_used_topic(path: Path, topic: str) -> None:
    topics = load_used_topics(path)
    if topic and topic not in topics:
        topics.append(topic)
    atomic_write_json(path, {"topics": topics})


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



def get_ceo_radar_hint() -> str:
    """Reads Master Empire CEO v6.0 directives & 8-Niche Competitor Radar angle (crash-safe)."""
    try:
        import json as _json
        from pathlib import Path as _Path
        p = _Path("config/ceo_directives.json")
        if not p.exists():
            return ""
        d = _json.loads(p.read_text(encoding="utf-8"))
        parts: list[str] = []
        angle = str((d.get("radar_opportunity") or {}).get("recommended_angle") or "").strip()
        if angle:
            parts.append(f"TRENDING NICHE DEMAND (100% original documentary story, NEVER copy): {angle}")
        winners = [str(w) for w in (d.get("winner_hooks") or [])[-3:] if w]
        if winners:
            parts.append("PROVEN WINNER HOOKS TO EMULATE: " + " | ".join(winners))
        avoids = [str(a) for a in (d.get("avoid_lessons") or [])[-3:] if a]
        if avoids:
            parts.append("AVOID: " + " | ".join(avoids))
        return ("\n" + "\n".join(parts) + "\n") if parts else ""
    except Exception:
        return ""


def generate_short_script(
    config: dict[str, Any],
    used_topics: list[str],
    analytics_feedback: str = "",
    trending_context: str = "",
) -> dict[str, Any]:
    if not (os.environ.get("GEMINI_API_KEY", "").strip() or os.environ.get("GROQ_API_KEY", "").strip()):
        raise RuntimeError("Both GEMINI_API_KEY and GROQ_API_KEY are missing.")

    preset_name = config.get("preset", "untold_docs")
    preset = config["presets"].get(preset_name) or next(iter(config["presets"].values()))
    niche_desc = config.get("custom_niche", "").strip() or preset["niche_prompt"]
    language = config.get("language", "English")
    avoid_block = "\n".join(f"- {t}" for t in used_topics[-80:]) if used_topics else "None yet."
    trend_block = f"\n{trending_context}\n" if trending_context.strip() else ""

    prompt = f"""Write ONE jaw-dropping, cinematic 60-90 second USA/Global YouTube Short mini-documentary script!

Channel Niche & 5 Dominating Pillars:
{niche_desc}

Language: {language}

{analytics_feedback}
{trend_block}
{get_ceo_radar_hint()}
Previously covered topics (NEVER repeat):
{avoid_block}

MANDATORY KALLAWAY SHORT-FORM + 9-SKILL DOCUMENTARY RULES:
1. FOUR S's HOOK (Sentence 1 — Subject, Stakes, Simple, Superclear): Instant 2-second visceral hook with exact date, clock time, number, or life-or-death stake. NEVER say "Hey guys", "Welcome back", or "Imagine".
2. LOCK-IN ZONE (Sentences 2-3): Immediately build proof, contrast common belief, or double down on the stake so viewers think "I have to hear how this ends."
3. BODY BLOCK 1 (Dopamine Hit #1): Hyper-specific real documented facts — exact year, city/facility, real names/roles, and physical mechanism.
4. 20-25 SECOND REHOOK (Attention Reset): Mid-way through the script, insert 1 clean contrast/curiosity pivot sentence (e.g. "That mistake alone should have ended it, but what happened forty minutes later was unthinkable.") to reset attention.
5. BODY BLOCK 2 (Dopamine Hit #2): Deliver the second jaw-dropping twist or hidden resolution.
6. DIRECT 1-LINE CTA (NO slow closing summary): Jump straight into a fresh, sharp topic-specific question (e.g., "Which moment shocked you most?" — STRICTLY NEVER say "yes or no" or "comment yes or no") + natural subscribe line.
7. STRICT LENGTH: 165-198 spoken words ONLY. Simple everyday words, clear sentence-to-sentence logic. NO em-dashes (—), en-dashes (–), semicolons, brackets, or emojis.
8. CAPTIONS THAT CONVERT ("description"): Add 1 bonus documented fact NOT spoken in the video + engaging question + 12-15 hashtags.
9. "pinned_comment": 1 short, high-engagement question comment (with 1 emoji) to post immediately after upload.
10. "tags": 12-15 high-search YouTube keyword tags (no #).
11. "location_stamp": 2-4 word stamp (e.g. "BOSTON • 1990").
12. "hook_headline": max 7 words matching this exact story.

Return ONLY valid JSON with keys:
"topic", "title", "hook_headline", "location_stamp", "script", "description", "pinned_comment", "tags"
"""

    data = call_llm_json(
        system_prompt="You are an elite Netflix-style mini-documentary writer for YouTube Shorts. Return ONLY valid JSON.",
        user_prompt=prompt,
        temperature=0.8,
        max_tokens=4500,
        tag="PanchamDocsScript",
    )

    for key in ["topic", "title", "hook_headline", "script", "description", "tags"]:
        if key not in data or not data[key]:
            raise ValueError(f"LLM response missing required field: {key}")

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
    if "#shorts" not in data["title"].lower():
        data["title"] = f"{data['title'][:66].strip()} #Shorts"
    return data
