"""Universal Viral Retention, Comment-Trigger & Subscribe Agent for ALL Pancham YouTube Shorts Channels.
STRICT RULE: NEVER output "yes or no", "comment yes or no", or robotic subscribe begging.
"""

from __future__ import annotations

import re
from typing import Any

from src.llm_router import call_llm_json
from src.utils import get_logger

logger = get_logger("viral_growth_agent")

BANNED_YESNO_RE = re.compile(
    r"(?:comment\s+)?(?:yes\s*(?:or|/|,)\s*no(?:\s+and\s+subscribe)?[?!.]*)",
    re.IGNORECASE,
)

NICHE_PROFILES: dict[str, dict[str, str]] = {
    "documentary": {
        "tone": "dramatic, investigative, mind-blowing true history",
        "fallback_comment": "Which detail in this story shocked you the most?",
        "fallback_subscribe": "Follow along for tomorrow's untold true story.",
        "fallback_pin": "Which moment in this story stunned you the most? 👇",
    },
    "comedy": {
        "tone": "playful, sarcastic, chaotic best-friend meme banter",
        "fallback_comment": "Tag the friend who ALWAYS pulls this move 😂",
        "fallback_subscribe": "Subscribe or your pillow stays warm tonight.",
        "fallback_pin": "Which side are you on — Dog 1 or Dog 2? 😂👇",
    },
    "horror": {
        "tone": "chilling, quiet dread, psychological thriller",
        "fallback_comment": "Which clue gave away the real ending first?",
        "fallback_subscribe": "Subscribe before 3 AM... if you dare.",
        "fallback_pin": "Did you catch the hidden clue in the first 3 seconds? 👀",
    },
    "science": {
        "tone": "fast, curious, mind-blowing 3D science explainer",
        "fallback_comment": "What wild 3D scenario should we test next?",
        "fallback_subscribe": "Subscribe for tomorrow's 3D science breakdown.",
        "fallback_pin": "What should we test in 3D next? Drop your idea below 👇",
    },
    "recap": {
        "tone": "gripping, fast-paced cinema thriller plot-twist narrator",
        "fallback_comment": "Which character did you suspect from the start?",
        "fallback_subscribe": "Subscribe for tomorrow's plot twist.",
        "fallback_pin": "Which clue gave the twist away to you? 🎬👇",
    },
    "animal_stories": {
        "tone": "heartwarming, emotional, inspiring animal rescue story",
        "fallback_comment": "What would you name this brave little hero?",
        "fallback_subscribe": "Subscribe for one heartwarming animal story every day.",
        "fallback_pin": "Drop a ❤️ if this loyal animal made your day!",
    },
}

SYSTEM_PROMPT = """You are an elite YouTube Shorts Retention & Viral Growth Director.
Your job is to analyze a draft YouTube Short's idea, hook, and script, and engineer:
1. A sharper 2-second scroll-stopping opening hook (only if the original hook can be stronger).
2. A crisp 5-8 word mid-video curiosity bridge that keeps viewers watching until the end.
3. A super short, GENUINE, story-specific question (6-11 words) that sparks real debate (e.g., "Which clue gave it away first?", "What would you have done in that room?", "Who do you think was lying?").
   STRICT BAN: NEVER use the phrase "yes or no", "comment yes or no", "yes/no", or "comment yes or no and subscribe"!
4. A natural, non-begging Subscribe line that matches the channel's exact tone (NEVER say "please like share and subscribe").
5. A ready-to-pin first comment that sparks real discussion (NO "yes or no").

Output STRICT JSON with these exact keys:
{
  "viral_score": 88,
  "upgraded_hook": "Sharp 8-13 word opening hook",
  "mid_retention_bridge": "Short 5-8 word curiosity line before the climax",
  "comment_question": "Genuine 6-11 word story-specific question (NO yes or no)",
  "subscribe_line": "Punchy 5-10 word tone-matched subscribe trigger",
  "combined_outro": "1 smooth spoken closing sentence combining comment_question + subscribe_line (12-18 words max)",
  "pinned_comment": "Engaging 1-line pinned discussion question with 1 emoji (NO yes or no)",
  "diagnosis": "1 short sentence explaining what makes this Short hook & convert"
}
"""


def sanitize_no_yes_or_no(text: str, fallback: str = "") -> str:
    """Strictly removes any 'yes or no' / 'comment yes or no and subscribe' phrasing."""
    cleaned = BANNED_YESNO_RE.sub("", str(text or "")).strip()
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" ,.-")
    if not cleaned or len(cleaned.split()) < 3:
        return fallback
    return cleaned


def _fallback_result(niche: str, hook: str) -> dict[str, Any]:
    prof = NICHE_PROFILES.get(niche, NICHE_PROFILES["science"])
    cq = prof["fallback_comment"]
    sl = prof["fallback_subscribe"]
    return {
        "viral_score": 80,
        "upgraded_hook": hook,
        "mid_retention_bridge": "Wait until you see what happens next.",
        "comment_question": cq,
        "subscribe_line": sl,
        "combined_outro": f"{cq} {sl}",
        "pinned_comment": prof["fallback_pin"],
        "diagnosis": "Applied verified niche fallback growth triggers.",
    }


def optimize_viral_triggers(
    niche: str,
    title: str,
    hook: str,
    script_summary: str,
    ending_line: str = "",
) -> dict[str, Any]:
    """Analyze any channel's Short script and return upgraded hook, comment bait, subscribe CTA & pinned comment."""
    key = niche.strip().lower()
    prof = NICHE_PROFILES.get(key, NICHE_PROFILES["science"])
    user_prompt = (
        f"Channel Niche: {key} (Tone: {prof['tone']})\n"
        f"Title: {title}\n"
        f"Draft Hook: {hook}\n"
        f"Story Summary: {script_summary[:900]}\n"
        f"Draft Ending: {ending_line}\n\n"
        "Analyze this Short and craft the highest-retention hook, mid-video watch trigger, "
        "a genuine story-specific question (STRICTLY NO 'yes or no'), and natural subscribe line."
    )
    try:
        res = call_llm_json(SYSTEM_PROMPT, user_prompt, temperature=0.72, max_tokens=700, tag=f"growth_{key}")
        cq = sanitize_no_yes_or_no(str(res.get("comment_question") or ""), prof["fallback_comment"])
        sl = sanitize_no_yes_or_no(str(res.get("subscribe_line") or ""), prof["fallback_subscribe"])
        combined = sanitize_no_yes_or_no(str(res.get("combined_outro") or ""), f"{cq} {sl}")
        pinned = sanitize_no_yes_or_no(str(res.get("pinned_comment") or ""), prof["fallback_pin"])
        out = {
            "viral_score": int(res.get("viral_score", 85)),
            "upgraded_hook": str(res.get("upgraded_hook") or hook).strip(),
            "mid_retention_bridge": str(res.get("mid_retention_bridge") or "").strip(),
            "comment_question": cq,
            "subscribe_line": sl,
            "combined_outro": combined,
            "pinned_comment": pinned,
            "diagnosis": str(res.get("diagnosis") or "").strip(),
        }
        logger.info("Viral Growth Agent [%s] score=%d | outro='%s'", key, out["viral_score"], out["combined_outro"])
        return out
    except Exception as exc:
        logger.warning("Viral Growth Agent [%s] fallback used (%s)", key, exc)
        return _fallback_result(key, hook)
