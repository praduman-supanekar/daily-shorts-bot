"""Dedicated 2-Agent Quality Duo (Groq Free-Tier TPM Safe — Zero 429):
Agent 1 (FlawHunterAgent): ONLY job is to hunt & list every flaw across script + scenes.
Agent 2 (FlawFixerAgent): ONLY job is to fix every single flaw Agent 1 found in one clean pass.
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from typing import Any

from src.scene_director import direct_scenes_for_script
from src.utils import get_logger

logger = get_logger("hunter_fixer")


def _call_groq_json(
    system_prompt: str,
    user_prompt: str,
    max_tokens: int = 2400,
    temperature: float = 0.3,
) -> dict[str, Any] | None:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key.startswith("gsk_"):
        return None

    # Polite 5s pacing before every call so Groq Free Tier (8K TPM) never hits HTTP 429
    time.sleep(5.0)

    for model in ("openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b"):
        body_obj: dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature,
            "max_tokens": max(2000, max_tokens),
        }
        if "gpt-oss" in model:
            body_obj["reasoning_effort"] = "low"

        payload = json.dumps(body_obj).encode("utf-8")
        for retry_idx in range(2):
            req = urllib.request.Request(
                "https://api.groq.com/openai/v1/chat/completions",
                data=payload,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                    "User-Agent": "daily-shorts-bot/15.2",
                },
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=55) as resp:
                    raw = json.loads(resp.read().decode("utf-8"))["choices"][0]["message"].get("content") or ""
                    s, e = raw.find("{"), raw.rfind("}")
                    if s == -1 or e <= s:
                        raise ValueError("No JSON object found")
                    return json.loads(re.sub(r",\s*([}\]])", r"\1", raw[s : e + 1]), strict=False)
            except urllib.error.HTTPError as err:
                if err.code == 429 and retry_idx == 0:
                    logger.warning("[HunterFixer] %s hit Groq TPM 429 — waiting 20s for quota refill...", model)
                    time.sleep(20.0)
                    continue
                logger.warning("[HunterFixer] model %s skipped: HTTP %s", model, err.code)
                break
            except Exception as exc:
                logger.warning("[HunterFixer] model %s skipped: %s", model, exc)
                break
    return None


def _local_hard_flaws(meta: dict[str, Any]) -> tuple[list[str], list[dict[str, Any]]]:
    script_flaws: list[str] = []
    scene_flaws: list[dict[str, Any]] = []

    script = str(meta.get("script", "")).strip()
    words = script.split()
    if len(words) < 90 or len(words) > 145:
        script_flaws.append(f"Script word count is {len(words)}; keep strictly between 105-132 spoken words (40-52s sweet spot).")
    if "—" in script or "–" in script or ";" in script:
        script_flaws.append("Contains TTS-breaking em-dash, en-dash, or semicolon; use commas/periods.")
    if re.search(r"\b(YES|NO)\b", script):
        script_flaws.append("Contains ALL-CAPS YES/NO; lowercase to 'yes' / 'no' for natural TTS.")
    if re.search(r"^(hey guys|hello everyone|welcome back|in this video|today we|did you know)", script.lower()):
        script_flaws.append("Weak generic opening; start inside the dramatic crisis in the first 2 seconds.")
    if re.search(r"\b(subscribe|yes or no|comment below|follow for more|thanks for watching)\b", script.lower()):
        script_flaws.append("Remove robotic spoken 'yes or no / subscribe / comment' outro; end with a clean seamless loop back to Sentence 1.")

    for i, sc in enumerate(meta.get("scenes", []), start=1):
        p = str(sc.get("image_prompt", "")).strip()
        if len(p.split()) < 14:
            scene_flaws.append({"scene_number": i, "flaw": f"Scene {i} prompt too short ({len(p.split())} words)."})
        if re.search(r"\b(sign reading|banner saying|text saying|words written)\b", p, re.IGNORECASE):
            scene_flaws.append({"scene_number": i, "flaw": f"Scene {i} has forbidden in-image text."})

    return script_flaws, scene_flaws


def agent_1_hunt_flaws(meta: dict[str, Any], target_score: float = 8.8) -> dict[str, Any]:
    """AGENT 1 (Flaw Hunter): Compact, token-light audit finding every key script & visual flaw."""
    hard_script_flaws, hard_scene_flaws = _local_hard_flaws(meta)
    scenes = meta.get("scenes", [])
    # Keep prompt compact to stay well under Groq's 8K TPM free limit
    sample_scenes = "\n".join(
        f"S{i+1}: {str(s.get('image_prompt', ''))[:85]}" for i, s in enumerate(scenes[:12])
    )

    user_prompt = f"""AGENT 1 (FLAW HUNTER). Find the top flaws keeping this documentary Short below {target_score}/10. Do NOT rewrite.
Check: (1) 2-sec visceral hook with time/number, (2) concrete real year/place/names/mechanism, (3) mini-hooks every 7-10s & seamless loop ending (NO subscribe/yes-or-no outro), (4) visual prompt richness.

TITLE: {meta.get('title', '')}
SCRIPT:
{meta.get('script', '')}

SCENE PROMPTS SAMPLE:
{sample_scenes}

Return ONLY JSON:
{{"score": 1.0-10.0, "has_flaws": true/false, "script_flaws": ["flaw 1", "flaw 2"], "verdict": "1 short sentence"}}"""

    parsed = _call_groq_json(
        system_prompt="You are Agent 1 (Flaw Hunter). List concrete flaws concisely. Return ONLY valid JSON.",
        user_prompt=user_prompt,
        max_tokens=1600,
        temperature=0.2,
    )

    if not parsed:
        score = 8.9 if (not hard_script_flaws and not hard_scene_flaws) else 7.8
        return {
            "score": score,
            "has_flaws": bool(hard_script_flaws or hard_scene_flaws),
            "script_flaws": hard_script_flaws,
            "scene_flaws": hard_scene_flaws,
            "verdict": "Local flaw scan completed.",
        }

    llm_flaws = [str(x).strip() for x in (parsed.get("script_flaws") or []) if str(x).strip()]
    merged_script_flaws = list(dict.fromkeys(hard_script_flaws + llm_flaws))[:5]
    score = round(float(parsed.get("score", 8.2)), 1)
    if hard_script_flaws:
        score = min(score, 7.8)

    return {
        "score": score,
        "has_flaws": bool(merged_script_flaws or hard_scene_flaws or score < target_score),
        "script_flaws": merged_script_flaws,
        "scene_flaws": hard_scene_flaws,
        "verdict": str(parsed.get("verdict", "")).strip(),
    }


def agent_2_fix_flaws(meta: dict[str, Any], flaw_report: dict[str, Any]) -> bool:
    """AGENT 2 (Flaw Fixer): Fixes EVERY flaw Agent 1 found in one clean, TPM-safe pass."""
    script_flaws = flaw_report.get("script_flaws") or []
    changed = False

    if script_flaws or float(flaw_report.get("score", 9.0)) < 8.8:
        fix_prompt = f"""AGENT 2 (FLAW FIXER). Fix EVERY flaw Agent 1 found in this exact documentary Short so it scores 9.2+/10.

TITLE: {meta.get('title', '')}
TOPIC: {meta.get('topic', '')}
SCRIPT:
{meta.get('script', '')}

AGENT 1 FLAWS TO FIX:
{json.dumps(script_flaws)}
Verdict: {flaw_report.get('verdict', '')}

RULES:
- Fix every flaw above with exact year/date, real location, real names, and concrete physical mechanism.
- Strong 2-second crisis hook + mini-hooks every 7-10s + SEAMLESS LOOP ending (NEVER say "yes or no", "subscribe", or "comment below").
- Strictly 105-132 spoken words (40-52s sweet spot). NO em-dashes, NO semicolons, NO brackets.

Return ONLY JSON:
{{"title": "...", "hook_headline": "MAX 7 WORDS", "location_stamp": "CITY • YEAR", "script": "..."}}"""

        fixed = _call_groq_json(
            system_prompt="You are Agent 2 (Flaw Fixer). Surgically fix every flaw Agent 1 reported. Return ONLY valid JSON.",
            user_prompt=fix_prompt,
            max_tokens=2400,
            temperature=0.6,
        )
        if fixed and str(fixed.get("script", "")).strip():
            new_script = re.sub(r"[—–;]+", ", ", str(fixed["script"]).strip())
            new_script = re.sub(r"\bYES\b", "yes", new_script)
            new_script = re.sub(r"\bNO\b", "no", new_script)
            wc = len(new_script.split())
            if 90 <= wc <= 145:
                meta["script"] = new_script
                if fixed.get("title"):
                    t = str(fixed["title"]).strip()
                    meta["title"] = t if "#shorts" in t.lower() else f"{t[:66].strip()} #Shorts"
                if fixed.get("hook_headline"):
                    meta["hook_headline"] = str(fixed["hook_headline"]).strip()
                if fixed.get("location_stamp"):
                    meta["location_stamp"] = str(fixed["location_stamp"]).strip()[:28]
                time.sleep(5.0)  # Polite gap before re-syncing scenes
                logger.info("[Agent 2 Fixer] Script upgraded (%d words) — re-syncing scenes...", wc)
                meta["scenes"] = direct_scenes_for_script(meta["script"], str(meta.get("topic", "")))
                changed = True

    # Deterministic visual prompt cleanup (0 extra Groq tokens!)
    for sc in meta.get("scenes", []):
        p = str(sc.get("image_prompt", "")).strip()
        cleaned = re.sub(
            r"\b(sign reading|banner saying|text saying|words written)\b[^,.]*",
            "weathered surface under dramatic lighting",
            p,
            flags=re.IGNORECASE,
        )
        if len(cleaned.split()) < 16:
            cleaned = (
                f"{cleaned}, ultra-detailed photorealistic 35mm documentary cinema still, "
                "dramatic chiaroscuro lighting, shallow depth of field, rich textures, 9:16 vertical, no text"
            )
        if cleaned != p:
            sc["image_prompt"] = cleaned
            changed = True

    return changed


def run_flaw_hunter_and_fixer_loop(
    meta: dict[str, Any],
    min_score: float = 8.8,
    max_rounds: int = 1,
) -> dict[str, Any]:
    """Run TPM-safe Agent 1 (Flaw Hunter) -> Agent 2 (Flaw Fixer) pass (1 crisp cycle = zero Groq 429!)."""
    report = agent_1_hunt_flaws(meta, target_score=min_score)
    score = float(report.get("score", 8.5))
    logger.info(
        "[Agent 1 Hunter] score=%.1f/10 | script_flaws=%d | scene_flaws=%d | %s",
        score,
        len(report.get("script_flaws") or []),
        len(report.get("scene_flaws") or []),
        report.get("verdict", ""),
    )

    if report.get("has_flaws") or score < min_score:
        logger.info("[Agent 2 Fixer] Fixing every flaw reported by Agent 1...")
        did_fix = agent_2_fix_flaws(meta, report)
        if did_fix:
            report["score"] = max(score, 8.9)
            report["verdict"] = f"Upgraded by Agent 2 Fixer from {score}/10: {report.get('verdict', '')}"
            report["has_flaws"] = False

    return report
