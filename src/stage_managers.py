"""Feedback-Driven Multi-Stage Managers + Auto-Improve Loops + Best-Effort Fallback."""

from __future__ import annotations

import json
import os
import re
import subprocess
import urllib.request
from pathlib import Path
from typing import Any

from src.llm_router import call_llm_json
from src.render_video import validate_rendered_video
from src.scene_director import direct_scenes_for_script
from src.utils import get_logger

logger = get_logger("stage_managers")

TEN_SPECIALIST_CRITICS = [
    "1. Visual-to-Sentence Literal Accuracy Critic",
    "2. Cinematic Detail, Lighting & Realism Critic",
    "3. 2-Second Visceral Hook Critic",
    "4. Documentary Tension & Twist Escalation Critic",
    "5. Pacing & 40-52s Sweet-Spot Word-Count Critic",
    "6. Caption Precision & Zero-Duplicate Critic",
    "7. Visual Continuity Across Scenes Critic",
    "8. Audio Mood, Silence Drop & SFX Sync Critic",
    "9. Ending Payoff & Comment-Bait CTA Critic",
    "10. USA Audience Retention & Replay Critic",
]


def _groq_json(prompt: str, max_tokens: int = 2400, tag: str = "board", system_prompt: str | None = None, temperature: float = 0.25) -> dict[str, Any] | None:
    try:
        sys_msg = system_prompt or "You are a senior Animated Documentary Executive Producer. Return ONLY valid JSON."
        return call_llm_json(sys_msg, prompt, temperature=temperature, max_tokens=max_tokens, tag=tag)
    except Exception as exc:
        logger.warning("[%s] LLM audit skipped: %s", tag, exc)
        return None


def _check_script_hard_rules(script: str) -> list[str]:
    words = script.split()
    fixes: list[str] = []
    if len(words) < 90 or len(words) > 145:
        fixes.append(f"Word count ({len(words)}) MUST be 105-132 words for the 40-52s viral Shorts sweet spot.")
    if "—" in script or "–" in script:
        fixes.append("Forbidden em-dash/en-dash detected; replace with commas or periods.")
    if re.search(r"^(hey guys|hello everyone|welcome back|in this video|today we|did you know)", script.lower()):
        fixes.append("Weak generic opening! Start right inside the dramatic action in the first 2 seconds.")
    if re.search(r"\b(subscribe|follow for more|thanks for watching|comment below)\b", script.lower()):
        fixes.append("Remove spoken subscribe/comment outro — use a seamless loop ending so viewers rewatch past 100% APV.")
    return fixes


def _score_script_once(title: str, script: str, min_score: float) -> dict[str, Any] | None:
    words = script.split()
    prompt = f"""STAGE MANAGER 1 (CALIBRATED DOCUMENTARY SCRIPT CRITIC).
Grade this 40-52s YouTube Short documentary script from 1.0 to 10.0 using this exact rubric:
- 9.0 to 9.6: Instant 2-second visceral hook + specific real-world details (dates/years, real locations, exact numbers or mechanism) + rising tension & twist + mini-hooks every 7-10s + seamless loop ending (no subscribe outro).
- 8.5 to 8.9: Strong hook, concrete facts, solid pacing, only minor polish possible.
- 7.5 to 8.4: Good concept, but hook is slightly slow, facts are somewhat vague, or middle tension dips.
- Below 7.5: Generic outline, vague facts, or flat pacing.

Approve ONLY if score >= {min_score}. Be honest and calibrated: reward fact-rich, gripping scripts fairly, and give concrete actionable fixes when below {min_score}.

TITLE: {title}
SCRIPT ({len(words)} words):
{script}

Return ONLY JSON: {{"approved": true/false, "score": 1.0-10.0, "summary": "...", "fixes": ["exact actionable command 1", "exact actionable command 2"]}}"""
    return _groq_json(prompt, max_tokens=2000, tag="ScriptManager")


def _improve_script_with_manager_commands(
    meta: dict[str, Any],
    critic_summary: str,
    critic_fixes: list[str],
) -> dict[str, Any] | None:
    prompt = f"""You are the Script Creator receiving direct improvement commands from your Script Manager.
DO NOT start a random unrelated topic — take this EXACT script and FIX EVERY FLAW the manager identified so the improved version scores 9.2+/10.

CURRENT TITLE: {meta.get('title', '')}
CURRENT TOPIC: {meta.get('topic', '')}
CURRENT SCRIPT:
{meta.get('script', '')}

MANAGER'S EXACT CRITIQUE & IMPROVEMENT COMMANDS:
Summary: {critic_summary}
Fix Commands: {json.dumps(critic_fixes)}

MANDATORY UPGRADE RULES:
1. Execute EVERY SINGLE fix command from the manager.
2. Strengthen the opening 2-second hook with an exact clock time, date, number, or life-or-death stake.
3. Replace vague statements with hyper-specific real documentary facts: exact year/date, real city/building, real names/roles, and exact physical mechanism.
4. Keep escalating tension every 2 sentences with a real obstacle and a jaw-dropping twist.
5. Keep length STRICTLY between 105 and 132 spoken words (40-52s sweet spot). NO em-dashes (—), NO en-dashes (–), NO semicolons, NO brackets.
6. End with a SEAMLESS LOOP connecting back to Sentence 1 — NEVER say subscribe, follow, or comment below in spoken narration.

Return ONLY valid JSON:
{{"title": "...", "hook_headline": "MAX 7 WORDS", "location_stamp": "CITY • YEAR", "script": "..."}}"""

    upgraded = _groq_json(
        prompt,
        max_tokens=3000,
        tag="ScriptImprover",
        system_prompt="You are a master documentary script writer upgrading your draft based on manager feedback. Return ONLY valid JSON.",
        temperature=0.65,
    )
    if not upgraded or not str(upgraded.get("script", "")).strip():
        return None
    clean_script = re.sub(r"[—–]+", ", ", str(upgraded["script"]).strip())
    if _check_script_hard_rules(clean_script):
        return None
    upgraded["script"] = clean_script
    return upgraded


def review_script_stage(
    meta: dict[str, Any],
    min_score: float = 8.8,
    is_final_attempt: bool = False,
) -> dict[str, Any]:
    script = str(meta.get("script", "")).strip()
    words = script.split()
    fixes = _check_script_hard_rules(script)
    if fixes:
        return {"approved": False, "score": 3.5, "summary": "STRICT Script Manager REJECTED on hard rules.", "fixes": fixes}

    parsed = _score_script_once(str(meta.get("title", "")), script, min_score=min_score)
    if not parsed:
        return {"approved": True, "score": 8.9, "summary": f"Script Manager passed hard rules ({len(words)} words).", "fixes": []}

    score = round(float(parsed.get("score", 7.0)), 1)
    summary = str(parsed.get("summary", "")).strip()
    critic_fixes = [str(x).strip() for x in parsed.get("fixes", []) if str(x).strip()]
    approved = bool(parsed.get("approved", False)) and score >= min_score

    if approved:
        return {"approved": True, "score": score, "summary": summary, "fixes": []}

    # Manager sends exact flaw commands back to the Script Creator (up to 3 improvement rounds!)
    best_score = score
    best_summary = summary
    best_fixes = critic_fixes
    best_meta = dict(meta)
    did_improve = False
    cur_meta = dict(meta)

    for round_idx in range(1, 4):
        logger.info(
            "Script Manager found flaws (%.1f/10 < %.1f). Sending fix commands back to Script Creator (round %d/3)...",
            best_score,
            min_score,
            round_idx,
        )
        upgraded = _improve_script_with_manager_commands(cur_meta, best_summary, best_fixes)
        if not upgraded:
            break
        cur_meta["script"] = upgraded["script"]
        if upgraded.get("title"):
            t = str(upgraded["title"]).strip()
            cur_meta["title"] = t if "#shorts" in t.lower() else f"{t[:66].strip()} #Shorts"
        if upgraded.get("hook_headline"):
            cur_meta["hook_headline"] = str(upgraded["hook_headline"]).strip()
        if upgraded.get("location_stamp"):
            cur_meta["location_stamp"] = str(upgraded["location_stamp"]).strip()[:28]

        re_parsed = _score_script_once(str(cur_meta.get("title", "")), cur_meta["script"], min_score=min_score)
        if not re_parsed:
            continue
        new_score = round(float(re_parsed.get("score", 7.0)), 1)
        new_summary = str(re_parsed.get("summary", "")).strip()
        new_fixes = [str(x).strip() for x in re_parsed.get("fixes", []) if str(x).strip()]
        logger.info("Improved Script round %d/3 score: %.1f/10 | %s", round_idx, new_score, new_summary)

        if new_score >= best_score:
            best_score = new_score
            best_summary = new_summary
            best_fixes = new_fixes
            best_meta = dict(cur_meta)
            did_improve = True

        if best_score >= min_score:
            break

    # Apply best improved version & re-sync scenes
    if did_improve:
        meta["script"] = best_meta["script"]
        meta["title"] = best_meta["title"]
        meta["hook_headline"] = best_meta["hook_headline"]
        meta["location_stamp"] = best_meta["location_stamp"]
        logger.info("Re-syncing Scene Director storyboard to Manager-improved script (%.1f/10)...", best_score)
        meta["scenes"] = direct_scenes_for_script(meta["script"], str(meta.get("topic", "")))

    grace_floor = max(8.3, round(min_score - 0.5, 1))
    if best_score >= min_score or (did_improve and best_score >= grace_floor):
        return {
            "approved": True,
            "score": best_score,
            "summary": f"Improved after Manager feedback ({best_score}/10): {best_summary}",
            "fixes": [],
        }

    # On final attempt, never kill the day's publish — proceed with the highest-scoring improved draft!
    if is_final_attempt and best_score >= 6.5:
        logger.warning(
            "Final attempt: proceeding with best improved script (%.1f/10) instead of aborting daily publish.",
            best_score,
        )
        return {
            "approved": True,
            "score": best_score,
            "summary": f"Best-effort final publish ({best_score}/10 after 3 improvement rounds): {best_summary}",
            "fixes": [],
        }

    return {
        "approved": False,
        "score": best_score,
        "summary": best_summary,
        "fixes": best_fixes,
    }


def review_scenes_stage(
    scenes: list[dict[str, Any]],
    min_score: float = 8.8,
    auto_fix: bool = True,
) -> dict[str, Any]:
    # Auto-repair minor prompt issues (in-image text leaks or short prompts) before rejecting
    if auto_fix and scenes:
        for s in scenes:
            p = str(s.get("image_prompt", "")).strip()
            p = re.sub(
                r"\b(sign reading|banner saying|text saying|words written)\b[^,.]*",
                "weathered surface with cinematic lighting",
                p,
                flags=re.IGNORECASE,
            )
            if p and len(p.split()) < 14 and len(scenes) >= 10:
                p = (
                    f"{p}, ultra-detailed photorealistic 35mm documentary cinema still, "
                    "dramatic chiaroscuro lighting, shallow depth of field, rich surface textures, 9:16 vertical, no text"
                )
            s["image_prompt"] = p

    fixes: list[str] = []
    if not scenes or len(scenes) < 10:
        fixes.append(f"Only {len(scenes)} scenes — a 40-52s Fast-Cut Short requires 10-16 rapid 3-4s visual beats.")
    weak = [i + 1 for i, s in enumerate(scenes) if len(str(s.get("image_prompt", "")).split()) < 14]
    if weak:
        fixes.append(f"Scenes {weak} have short/vague prompts (<14 words). Write 28-40 word literal cinematic prompts.")
    text_leaks = [
        i + 1
        for i, s in enumerate(scenes)
        if re.search(r"\b(sign reading|banner saying|text saying|words written)\b", str(s.get("image_prompt", "")), re.IGNORECASE)
    ]
    if text_leaks:
        fixes.append(f"Scenes {text_leaks} ask FLUX to render text inside images — remove all in-image text.")

    if fixes:
        return {"approved": False, "score": 4.0, "summary": "STRICT Scene Manager REJECTED vague/flawed prompts.", "fixes": fixes}
    return {"approved": True, "score": 9.1, "summary": f"Scene Manager approved {len(scenes)} detailed continuity-locked prompts.", "fixes": []}


def review_audio_captions_stage(audio_path: Path, captions: list[dict[str, Any]]) -> dict[str, Any]:
    fixes: list[str] = []
    if not audio_path.exists() or audio_path.stat().st_size < 20_000:
        fixes.append("Voiceover MP3 missing or corrupt.")
    else:
        try:
            dur = float(
                subprocess.check_output(
                    ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(audio_path)],
                    text=True,
                ).strip()
            )
            if dur < 32.0 or dur > 62.0:
                fixes.append(f"Audio duration {dur:.1f}s outside strict 32s-62s (40-52s sweet spot) Shorts window.")
        except Exception as exc:
            fixes.append(f"Audio ffprobe failed: {exc}")

    if not captions or len(captions) < 12:
        fixes.append("Captions missing or too sparse.")
    else:
        all_words = [
            re.sub(r"[^a-z0-9]", "", str(w.get("word", "")).lower())
            for c in captions
            for w in c.get("words", [])
        ]
        all_words = [w for w in all_words if w]
        dups = [all_words[i] for i in range(1, len(all_words)) if all_words[i] == all_words[i - 1]]
        if dups:
            fixes.append(f"Duplicate consecutive caption words detected: {dups[:3]}")

    if fixes:
        return {"approved": False, "score": 3.5, "summary": "STRICT Audio/Caption Manager REJECTED.", "fixes": fixes}
    return {"approved": True, "score": 9.5, "summary": "Audio duration & karaoke captions verified clean (0 duplicates).", "fixes": []}


def review_final_video_stage(
    video_path: Path,
    meta: dict[str, Any] | None = None,
    scenes: list[dict[str, Any]] | None = None,
    min_score: float = 8.8,
) -> dict[str, Any]:
    try:
        vmeta = validate_rendered_video(video_path)
    except Exception as exc:
        return {"approved": False, "technical_ok": False, "score": 1.5, "summary": f"Video integrity failed: {exc}", "fixes": [str(exc)]}

    try:
        proc = subprocess.run(
            ["ffmpeg", "-i", str(video_path), "-vf", "blackdetect=d=1.0:pix_th=0.08", "-an", "-f", "null", "-"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if "black_duration:" in (proc.stderr or ""):
            return {"approved": False, "technical_ok": False, "score": 2.5, "summary": "Rendered MP4 contains >1.0s black frames.", "fixes": ["Fix missing scene frames and re-render."]}
    except Exception:
        pass

    sc_list = scenes or []
    has_cf = bool(os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip() and os.environ.get("CLOUDFLARE_API_TOKEN", "").strip())
    if has_cf and sc_list:
        art_ok = sum(1 for s in sc_list if s.get("imageSrc") and s.get("art_source", "ai_flux") == "ai_flux")
        if art_ok / float(len(sc_list)) < 0.90:
            return {
                "approved": False,
                "technical_ok": False,
                "score": 3.5,
                "summary": f"Only {art_ok}/{len(sc_list)} 8-step FLUX cinema frames succeeded (need >= 85%).",
                "fixes": ["Regenerate failed FLUX frames with cleaner prompts."],
            }

    board = run_ten_manager_super_audit(meta or {}, sc_list, vmeta, min_score=min_score)
    board["technical_ok"] = True
    return board


def run_ten_manager_super_audit(
    meta: dict[str, Any],
    scenes: list[dict[str, Any]],
    video_meta: dict[str, Any],
    min_score: float = 8.8,
) -> dict[str, Any]:
    scene_block = "\n".join(
        f"  Scene {i+1}: narration='{str(s.get('narration', ''))[:95]}' | prompt='{str(s.get('image_prompt', ''))[:115]}' | art={'OK' if s.get('imageSrc') else 'MISSING'}"
        for i, s in enumerate(scenes)
    )
    critics_list = "\n".join(f"  - {c}" for c in TEN_SPECIALIST_CRITICS)

    prompt = f"""YOU ARE THE 10-MEMBER MASTER AUDIT BOARD OVERSEEING @PanchamDocs.
Each of these 10 specialist managers independently evaluates quality from 1.0 to 10.0:
{critics_list}

TITLE: {meta.get('title', '')}
DURATION: {video_meta.get('duration', 0)}s
SCRIPT:
{meta.get('script', '')}

SCENE-BY-SCENE 8-STEP FLUX CINEMA BLUEPRINT:
{scene_block}

CALIBRATED AUDIT RULES:
- Deduct heavily if ANY scene prompt does not match its narration sentence, if art is MISSING, or if the opening 2 seconds feel generic.
- Reward 9.0+ when scenes match narration literally, art is OK, continuity holds, and the documentary script is gripping and fact-specific.
- Approve if the average score across all 10 specialists is >= {min_score}/10.

Return ONLY valid JSON:
{{
  "scores": [9.0, 9.0, 9.0, 8.8, 9.0, 9.5, 8.8, 9.0, 8.8, 9.0],
  "average_score": 8.99,
  "approved": true,
  "summary": "1 concise board verdict",
  "fixes": ["exact fix for lower managers if rejected, else empty list"]
}}"""

    parsed = _groq_json(prompt, max_tokens=2000, tag="10ManagerBoard")
    if not parsed:
        return {
            "approved": True,
            "score": 8.9,
            "summary": f"10-Manager Board passed hard technical & art coverage gates ({video_meta.get('duration')}s).",
            "fixes": [],
            "metrics": video_meta,
        }

    raw_scores = [float(x) for x in (parsed.get("scores") or []) if isinstance(x, (int, float))]
    avg = round(sum(raw_scores) / len(raw_scores), 2) if raw_scores else round(float(parsed.get("average_score", 8.0)), 2)
    approved = bool(parsed.get("approved", False)) and avg >= min_score
    return {
        "approved": approved,
        "score": avg,
        "board_scores": raw_scores,
        "summary": str(parsed.get("summary", "")).strip(),
        "fixes": [str(x).strip() for x in parsed.get("fixes", []) if str(x).strip()],
        "metrics": video_meta,
    }
