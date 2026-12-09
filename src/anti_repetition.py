"""30-Day Hard Anti-Repetition, Entity Cooldown, Title Sanitizer & CEO Directives Bridge for @PanchamDocs."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from src.utils import get_logger, safe_read_json

logger = get_logger("anti_repetition")

# Raw internal pillar slugs that must NEVER leak into YouTube titles or topics
RAW_PILLAR_SLUGS = {
    "genius_heists_escapes",
    "real_survival_miracles",
    "historical_mysteries_treasures",
    "fbi_psychology_power",
    "mega_engineering_disasters",
    "retail_pricing_trap",
    "untold_docs",
}

# Recently overused stories from channel audit — kept on hard cooldown so LLM stops looping on them
HARD_COOLDOWN_ENTITIES = {
    "sherpa",
    "everest",
    "bowery",
    "hudson",
    "kramatorsk",
}

STOPWORDS = {
    "about", "after", "again", "against", "almost", "alone", "already", "also", "always",
    "another", "around", "because", "before", "behind", "being", "below", "between", "beyond",
    "break", "broke", "broken", "built", "called", "caused", "change", "changed", "could",
    "cracked", "crash", "crashes", "deadly", "death", "defying", "detail", "details", "disaster",
    "disasters", "documentary", "during", "engine", "engineering", "escape", "escapes", "every",
    "everything", "exact", "experts", "failed", "failure", "falling", "famous", "fatal", "first",
    "found", "from", "genius", "greatest", "happened", "heist", "heists", "hidden", "history",
    "historical", "hours", "human", "impossible", "inside", "into", "just", "killed", "known",
    "later", "lost", "made", "make", "mega", "million", "minute", "minutes", "miracle", "miracles",
    "more", "most", "mysteries", "mystery", "never", "night", "nothing", "once", "only", "other",
    "over", "overlooked", "pause", "people", "physics", "power", "psychology", "real", "rescue",
    "rescued", "revealed", "saved", "saves", "second", "seconds", "secret", "secrets", "short",
    "shorts", "should", "silent", "single", "still", "stop", "stories", "story", "survive",
    "survived", "survives", "survival", "tactic", "tactics", "that", "their", "them", "then",
    "there", "these", "they", "thing", "think", "this", "those", "three", "through", "tiny",
    "today", "trap", "treasure", "treasures", "trick", "true", "truth", "under", "unsolved",
    "until", "untold", "using", "very", "video", "what", "when", "where", "which", "while",
    "whiteout", "blizzard", "will", "with", "without", "world", "would", "year", "years", "your",
    "zone", "days", "inch", "bolt",
}

SNAKE_CASE_RE = re.compile(r"\b[a-z]{2,}_[a-z0-9_]{2,}\b")
BROKEN_TRAP_RE = re.compile(r"stop\s+falling\s+for\s+this\b.+\btrap!?", re.IGNORECASE)


def contains_raw_code_slug(text: str) -> bool:
    t = (text or "").strip()
    if not t:
        return False
    low = t.lower()
    if any(slug in low for slug in RAW_PILLAR_SLUGS):
        return True
    if SNAKE_CASE_RE.search(t):
        return True
    if BROKEN_TRAP_RE.search(t):
        return True
    return False


def validate_title_clean(title: str) -> tuple[bool, str]:
    """Hard pre-upload gate: guarantees no snake_case pillar slug or broken template reaches YouTube."""
    t = (title or "").strip()
    if len(t) < 12:
        return False, "title_too_short"
    if any(slug in t.lower() for slug in RAW_PILLAR_SLUGS):
        return False, "raw_pillar_slug_in_title"
    if SNAKE_CASE_RE.search(t):
        return False, "snake_case_identifier_in_title"
    if BROKEN_TRAP_RE.search(t):
        return False, "broken_trap_template_in_title"
    return True, "ok"


def sanitize_title(title: str, fallback_headline: str = "") -> str:
    """Clean any accidental snake_case/template leakage and normalize #Shorts ending."""
    raw = (title or "").strip().strip('"').strip("'")
    if contains_raw_code_slug(raw) and fallback_headline.strip():
        raw = fallback_headline.strip()
    # Replace any remaining snake_case tokens with clean Title Case words
    raw = SNAKE_CASE_RE.sub(lambda m: m.group(0).replace("_", " ").title(), raw)
    raw = re.sub(r"\s+", " ", raw).strip()
    if not raw:
        raw = "The Untold True Story Nobody Expected"
    if "#shorts" not in raw.lower():
        raw = f"{raw[:88].strip()} #Shorts"
    return raw[:100].strip()


def sanitize_topic(topic: str, title: str = "") -> str:
    """Ensure stored topic is a clean human story name, never a snake_case pillar slug."""
    t = (topic or "").strip()
    if not t or contains_raw_code_slug(t):
        cleaned = re.sub(r"#shorts\b", "", title or "", flags=re.IGNORECASE).strip(" -|—:")
        if cleaned and not contains_raw_code_slug(cleaned):
            return cleaned[:80]
        return SNAKE_CASE_RE.sub(lambda m: m.group(0).replace("_", " ").title(), t)[:80] or "Untold True Story"
    return t[:100]


def extract_entities(text: str) -> set[str]:
    """Extract high-signal story keywords/entities (names, places, years, specific nouns)."""
    clean = re.sub(r"#\w+", " ", (text or "").lower())
    clean = SNAKE_CASE_RE.sub(" ", clean)
    tokens = re.findall(r"[a-z]{4,}|\b(?:18|19|20)\d{2}\b|\b\d{3}\b", clean)
    return {tok for tok in tokens if tok not in STOPWORDS and tok not in RAW_PILLAR_SLUGS}


def load_ceo_directives(directives_path: Path) -> dict[str, Any]:
    """Read config/ceo_directives.json pushed by Master Empire CEO (safe fallback if missing)."""
    data = safe_read_json(directives_path, {})
    return data if isinstance(data, dict) else {}


def format_ceo_directives_prompt(directives: dict[str, Any]) -> str:
    """Format Empire CEO directives (winner hooks, avoid lessons, banned topics, radar hint) for LLM."""
    if not directives:
        return ""
    lines = ["MASTER EMPIRE CEO DIRECTIVES (FOLLOW STRICTLY):"]
    banned = [str(x).strip() for x in (directives.get("banned_topics") or []) if str(x).strip()]
    if banned:
        lines.append("  - CEO BANNED TOPICS (DO NOT TOUCH): " + ", ".join(banned[:20]))
    avoid = [str(x).strip() for x in (directives.get("avoid_lessons") or []) if str(x).strip()]
    if avoid:
        lines.append("  - AVOID LESSONS: " + " | ".join(avoid[:5]))
    winners = [str(x).strip() for x in (directives.get("winner_hooks") or []) if str(x).strip()]
    if winners:
        lines.append("  - WINNING HOOK PATTERNS: " + " | ".join(winners[:5]))
    radar = str(directives.get("radar_hint") or directives.get("opportunity_radar_hint") or "").strip()
    if radar:
        lines.append(f"  - OPPORTUNITY RADAR HINT: {radar[:240]}")
    phase2 = [str(x).strip() for x in (directives.get("phase2_rules") or []) if str(x).strip()]
    if phase2:
        lines.append("  - RETENTION RULES: " + " | ".join(phase2[:4]))
    return "\n".join(lines) if len(lines) > 1 else ""


def collect_recent_items(
    used_topics: list[str],
    history: list[dict[str, Any]],
    ceo_directives: dict[str, Any] | None = None,
    lookback_videos: int = 30,
) -> list[str]:
    """Collect clean human-readable recent stories/titles + CEO banned topics."""
    items: list[str] = []
    seen: set[str] = set()

    def _add(val: str) -> None:
        v = str(val or "").strip()
        if not v or v.lower() in RAW_PILLAR_SLUGS:
            return
        k = v.lower()
        if k not in seen:
            seen.add(k)
            items.append(v)

    for v in history[-lookback_videos:]:
        _add(str(v.get("title", "")))
        _add(str(v.get("topic", "")))
    for t in used_topics[-60:]:
        _add(str(t))
    if ceo_directives:
        for b in ceo_directives.get("banned_topics") or []:
            _add(str(b))
    return items


def check_repetition(
    candidate_topic: str,
    candidate_title: str,
    used_topics: list[str],
    history: list[dict[str, Any]],
    ceo_directives: dict[str, Any] | None = None,
    lookback_videos: int = 30,
) -> tuple[bool, str]:
    """Hard 30-day semantic/entity duplicate detector.

    Blocks a candidate if:
    1. It hits any HARD_COOLDOWN_ENTITIES (e.g., sherpa, everest) or CEO banned_topics.
    2. It shares >= 2 high-signal entities with any recent video/topic.
    3. Its token Jaccard similarity with any recent title/topic is >= 0.42.
    """
    cand_combo = f"{candidate_topic} {candidate_title}".strip()
    cand_entities = extract_entities(cand_combo)
    cand_low = cand_combo.lower()

    # 1. Hard cooldown entities (burned topics from audit)
    cooldown_hits = cand_entities & HARD_COOLDOWN_ENTITIES
    if cooldown_hits:
        return True, f"hard_cooldown_entity({', '.join(sorted(cooldown_hits))})"

    # 2. CEO explicit banned topics
    if ceo_directives:
        for b in ceo_directives.get("banned_topics") or []:
            b_str = str(b).strip().lower()
            if b_str and len(b_str) >= 4 and b_str in cand_low:
                return True, f"ceo_banned_topic('{b_str}')"

    # 3. Compare against last 30 videos + used_topics
    recent_items = collect_recent_items(used_topics, history, ceo_directives=None, lookback_videos=lookback_videos)
    cand_topic_low = (candidate_topic or "").strip().lower()
    cand_title_low = (candidate_title or "").strip().lower()

    for past in recent_items:
        past_low = past.lower()
        if cand_topic_low and cand_topic_low == past_low:
            return True, f"exact_topic_match('{past[:60]}')"
        if cand_title_low and cand_title_low == past_low:
            return True, f"exact_title_match('{past[:60]}')"

        past_entities = extract_entities(past)
        if not cand_entities or not past_entities:
            continue

        shared = cand_entities & past_entities
        if len(shared) >= 2:
            return True, f"entity_overlap({', '.join(sorted(shared))})_with('{past[:55]}')"

        union = cand_entities | past_entities
        jaccard = len(shared) / float(len(union)) if union else 0.0
        if jaccard >= 0.42 and len(shared) >= 1:
            return True, f"high_similarity({jaccard:.2f})_with('{past[:55]}')"

    return False, "fresh"


def build_strict_ban_prompt(
    used_topics: list[str],
    history: list[dict[str, Any]],
    ceo_directives: dict[str, Any] | None = None,
) -> str:
    """Build a crisp, unmissable anti-repetition block for the script LLM prompt."""
    recent_items = collect_recent_items(used_topics, history, ceo_directives=ceo_directives, lookback_videos=30)
    banned_entities = set(HARD_COOLDOWN_ENTITIES)
    for item in recent_items[-20:]:
        banned_entities.update(extract_entities(item))

    lines = [
        "STRICT 30-DAY ANTI-REPETITION LOCK (VIOLATION = AUTOMATIC REJECTION):",
        "- NEVER write another story about: " + ", ".join(sorted(banned_entities)[:35]),
    ]
    if recent_items:
        lines.append("- Recently covered stories (DO NOT repeat or remix ANY of these):")
        for item in recent_items[-20:]:
            lines.append(f"  * {item}")
    lines.append(
        "- Pick a 100% BRAND-NEW real documented case from a DIFFERENT country, era, and subject!"
    )
    return "\n".join(lines)
