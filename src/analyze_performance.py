"""Advanced Self-Improving YouTube Analytics Engine: safe JSON backup, engagement scoring, Pillar Rotation Guard, & Gemini/Groq Self-Critique."""

from __future__ import annotations

import json
import os
import random
import re
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.llm_router import call_llm_json
from src.utils import atomic_write_json, get_logger, safe_read_json

logger = get_logger("analytics")

VIDEO_TYPES = {
    "genius_heists_escapes": "A real-world genius museum heist, clever con, or impossible prison escape with jaw-dropping tactical details.",
    "real_survival_miracles": "A true human survival miracle against impossible odds (lost at sea, aviation emergency, desert/jungle rescue) told with gripping tension.",
    "historical_mysteries_treasures": "An unsolved historical mystery, lost gold treasure, or ancient engineering secret that still baffles modern experts.",
    "fbi_psychology_power": "A real FBI negotiation tactic, psychological mind-trick, or historical power law people can immediately recognize and use.",
    "mega_engineering_disasters": "A dramatic real-world skyscraper, bridge, ship, or space engineering failure caused by one tiny overlooked flaw.",
}

HOOK_STYLES = {
    "moment_of_crisis": "Drop straight into the exact second everything went wrong (e.g., 'At 17,000 feet, the cockpit window blew out').",
    "impossible_number": "Open with one mind-blowing real-world number or duration (e.g., '438 days lost at sea with zero food').",
    "unsolved_question": "Open with a chilling real mystery that still baffles experts today.",
    "secret_mechanism": "Open by revealing one tiny overlooked detail (a missing rivet, a 3-second pause) that changed everything.",
    "ticking_clock": "Open with an exact time and place right before an impossible heist, escape, or miracle unfolded.",
}

DEFAULT_STRATEGY: dict[str, Any] = {
    "iteration": 0,
    "do_rules": [],
    "avoid_rules": [],
    "next_experiment": "",
    "last_critique": "",
    "updated_at": "",
}


def load_history(path: Path) -> list[dict[str, Any]]:
    data = safe_read_json(path, {"videos": []})
    return list(data.get("videos", []))


def save_history(path: Path, videos: list[dict[str, Any]]) -> None:
    atomic_write_json(path, {"videos": videos})


def load_strategy_memory(path: Path) -> dict[str, Any]:
    data = safe_read_json(path, DEFAULT_STRATEGY)
    merged = dict(DEFAULT_STRATEGY)
    merged.update(data)
    return merged


def compute_engagement_score(views: int | None, likes: int | None, comments: int | None) -> float:
    """Weighted score blending reach + engagement quality (never relies on views alone)."""
    if views is None:
        return 0.0
    v = max(0, int(views))
    l = max(0, int(likes or 0))
    c = max(0, int(comments or 0))
    eng_rate = ((l + c * 2.5) / max(v, 25)) * 100.0
    return round(v + l * 15 + c * 30 + eng_rate * 20.0, 2)


def _fetch_stats_via_api(video_ids: list[str]) -> dict[str, dict[str, Any]]:
    stats: dict[str, dict[str, Any]] = {}
    if not video_ids:
        return stats
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build

        api_key = os.environ.get("YOUTUBE_API_KEY", "").strip()
        if api_key:
            yt = build("youtube", "v3", developerKey=api_key)
        else:
            cid = os.environ.get("YOUTUBE_CLIENT_ID", "").strip()
            csec = os.environ.get("YOUTUBE_CLIENT_SECRET", "").strip()
            rtok = os.environ.get("YOUTUBE_REFRESH_TOKEN", "").strip()
            if not all([cid, csec, rtok]):
                return stats
            creds = Credentials(
                token=None,
                refresh_token=rtok,
                token_uri="https://oauth2.googleapis.com/token",
                client_id=cid,
                client_secret=csec,
            )
            creds.refresh(Request())
            yt = build("youtube", "v3", credentials=creds)

        for i in range(0, len(video_ids), 50):
            resp = yt.videos().list(part="statistics", id=",".join(video_ids[i : i + 50])).execute()
            for item in resp.get("items", []):
                st = item.get("statistics", {})
                stats[item["id"]] = {
                    "views": int(st["viewCount"]) if "viewCount" in st else None,
                    "likes": int(st["likeCount"]) if "likeCount" in st else None,
                    "comments": int(st["commentCount"]) if "commentCount" in st else None,
                    "metrics_status": "api_ok",
                }
    except Exception as exc:
        logger.warning("YouTube API stats skipped (%s); trying public fallback.", exc)
    return stats


def _fetch_public_views_fallback(video_id: str) -> dict[str, Any] | None:
    """Return metrics dict on success, or None if unavailable (never fabricates 0)."""
    url = f"https://www.youtube.com/watch?v={video_id}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en-US,en;q=0.9"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
        v_m = re.search(r'"viewCount":"(\d+)"', html)
        l_m = re.search(r'"likeCount":(\d+)', html)
        c_m = re.search(r'"commentCount":\{"simpleText":"([\d,]+)"', html)
        if not v_m:
            return None
        return {
            "views": int(v_m.group(1)),
            "likes": int(l_m.group(1)) if l_m else None,
            "comments": int(c_m.group(1).replace(",", "")) if c_m else None,
            "metrics_status": "fallback_ok",
        }
    except Exception:
        return None


def _evolve_strategy_memory(
    videos: list[dict[str, Any]],
    strategy_path: Path,
    viewer_questions: list[str],
) -> dict[str, Any]:
    mem = load_strategy_memory(strategy_path)
    measured = [v for v in videos if v.get("metrics_status") != "unavailable" and v.get("views") is not None]
    if len(measured) < 2 or not (os.environ.get("GEMINI_API_KEY", "").strip() or os.environ.get("GROQ_API_KEY", "").strip()):
        return mem

    recent = measured[-10:]
    summary = "\n".join(
        f"- [{v.get('video_type', '?')} | {v.get('hook_style', '?')}] '{v.get('title', '')}' -> "
        f"views={v.get('views')}, likes={v.get('likes')}, comments={v.get('comments')}, score={v.get('score', 0)}"
        for v in recent
    )
    q_block = "\n".join(f"- {q}" for q in viewer_questions[:5]) if viewer_questions else "None yet."

    prompt = f"""You are a YouTube Shorts growth analyst improving @PanchamDocs based strictly on real available metrics.
Review the last {len(recent)} measured Shorts and audience questions:
{summary}

Recent viewer questions in comments:
{q_block}

Previous strategy rules:
{json.dumps(mem, ensure_ascii=False)}

Diagnose WHY lower-performing videos underperformed and WHY top videos won (consider engagement rate and topic diversity, not just views).
Return strictly valid JSON with keys:
- "do_rules": list of 3 concrete, actionable rules for today
- "avoid_rules": list of 2 concrete mistakes/patterns to avoid
- "next_experiment": 1 clear creative experiment to test next
- "last_critique": 1-sentence honest diagnosis of the latest video's performance
"""
    try:
        updated = call_llm_json(
            system_prompt="You are a YouTube Shorts growth analyst. Return ONLY valid JSON.",
            user_prompt=prompt,
            temperature=0.6,
            max_tokens=700,
            tag="strategy_critique",
        )
        mem["iteration"] = int(mem.get("iteration", 0)) + 1
        mem["do_rules"] = [str(x) for x in updated.get("do_rules", mem.get("do_rules", []))][:4]
        mem["avoid_rules"] = [str(x) for x in updated.get("avoid_rules", mem.get("avoid_rules", []))][:3]
        mem["next_experiment"] = str(updated.get("next_experiment", mem.get("next_experiment", "")))[:200]
        mem["last_critique"] = str(updated.get("last_critique", ""))[:220]
        mem["updated_at"] = datetime.now(timezone.utc).isoformat()
        atomic_write_json(strategy_path, mem)
        logger.info("Self-Critique #%d: %s", mem["iteration"], mem["last_critique"])
    except Exception as exc:
        logger.warning("Self-Critique skipped: %s", exc)
    return mem


def _pick_winner_bandit(
    keys: list[str],
    scores_map: dict[str, list[float]],
    exploit_prob: float = 0.55,
    recent_used: list[str] | None = None,
) -> tuple[str, dict[str, float]]:
    """Anti-repetition bandit: NEVER picks the exact same pillar/hook 2 runs in a row."""
    avgs = {k: (sum(scores_map[k]) / len(scores_map[k]) if scores_map[k] else 0.0) for k in keys}
    last_key = recent_used[-1] if recent_used else None
    last_two = set(recent_used[-2:]) if recent_used else set()

    eligible = [k for k in keys if k != last_key] or list(keys)
    # Prefer keys not used in the last 2 runs if possible
    fresh_pool = [k for k in eligible if k not in last_two] or eligible

    untested = [k for k in fresh_pool if not scores_map[k]]
    if untested:
        return untested[0], avgs

    best = max(eligible, key=lambda k: avgs[k])
    if random.random() < exploit_prob and avgs[best] > 0:
        return best, avgs
    others = [k for k in fresh_pool if k != best] or fresh_pool
    return random.choice(others), avgs


def analyze_channel_performance(
    history_path: Path,
    report_path: Path,
    strategy_path: Path | None = None,
    viewer_questions: list[str] | None = None,
    skip_network: bool = False,
) -> dict[str, Any]:
    videos = load_history(history_path)
    now_iso = datetime.now(timezone.utc).isoformat()

    if videos and not skip_network:
        ids = [v["video_id"] for v in videos if v.get("video_id")]
        api_stats = _fetch_stats_via_api(ids)
        for v in videos:
            vid = v.get("video_id", "")
            if not vid:
                continue
            st = api_stats.get(vid) or _fetch_public_views_fallback(vid)
            if st is None:
                v["metrics_status"] = "unavailable"
                v["last_checked"] = now_iso
                continue
            v["views"] = st["views"]
            if st["likes"] is not None:
                v["likes"] = st["likes"]
            if st["comments"] is not None:
                v["comments"] = st["comments"]
            v["metrics_status"] = st["metrics_status"]
            v["score"] = compute_engagement_score(v.get("views"), v.get("likes"), v.get("comments"))
            v["last_checked"] = now_iso
        save_history(history_path, videos)

    mem: dict[str, Any] = {}
    if strategy_path:
        mem = (
            _evolve_strategy_memory(videos, strategy_path, viewer_questions or [])
            if not skip_network
            else load_strategy_memory(strategy_path)
        )

    type_scores: dict[str, list[float]] = {k: [] for k in VIDEO_TYPES}
    hook_scores: dict[str, list[float]] = {k: [] for k in HOOK_STYLES}
    recent_types: list[str] = []
    recent_hooks: list[str] = []
    for v in videos:
        vt, hs = v.get("video_type"), v.get("hook_style")
        if vt in VIDEO_TYPES:
            recent_types.append(vt)
        if hs in HOOK_STYLES:
            recent_hooks.append(hs)
        if v.get("metrics_status") == "unavailable":
            continue
        if vt in type_scores:
            type_scores[vt].append(float(v.get("score", 0.0)))
        if hs in hook_scores:
            hook_scores[hs].append(float(v.get("score", 0.0)))

    chosen_type, type_avgs = _pick_winner_bandit(
        list(VIDEO_TYPES.keys()), type_scores, exploit_prob=0.55, recent_used=recent_types
    )
    chosen_hook, hook_avgs = _pick_winner_bandit(
        list(HOOK_STYLES.keys()), hook_scores, exploit_prob=0.55, recent_used=recent_hooks
    )

    part2_target = None
    view_counts = [int(v["views"]) for v in videos if isinstance(v.get("views"), (int, float)) and int(v["views"]) > 0]
    if len(view_counts) >= 3:
        avg_views = sum(view_counts) / float(len(view_counts))
        cands = [
            v
            for v in videos
            if isinstance(v.get("views"), (int, float))
            and int(v["views"]) >= max(500, avg_views * 2.0)
            and not v.get("part2_created", False)
        ]
        if cands:
            part2_target = max(cands, key=lambda x: int(x.get("views", 0)))

    best_type = max(type_avgs, key=lambda k: type_avgs[k]) if any(type_avgs.values()) else chosen_type
    best_hook = max(hook_avgs, key=lambda k: hook_avgs[k]) if any(hook_avgs.values()) else chosen_hook
    ranked = sorted(videos, key=lambda x: float(x.get("score", 0.0)), reverse=True)
    top_3 = ranked[:3]
    measured_count = sum(1 for v in videos if v.get("metrics_status") in ("api_ok", "fallback_ok"))
    totals = {
        "total_videos": len(videos),
        "measured_videos": measured_count,
        "total_views": sum(int(v.get("views") or 0) for v in videos),
        "total_likes": sum(int(v.get("likes") or 0) for v in videos),
        "total_comments": sum(int(v.get("comments") or 0) for v in videos),
    }

    report = {
        "updated_at": now_iso,
        **totals,
        "best_video_type": best_type,
        "today_video_type": chosen_type,
        "best_hook_style": best_hook,
        "today_hook_style": chosen_hook,
        "latest_ai_critique": mem.get("last_critique", ""),
        "next_experiment": mem.get("next_experiment", ""),
        "top_performing": [
            {
                "topic": v.get("topic", ""),
                "video_type": v.get("video_type", ""),
                "views": v.get("views"),
                "likes": v.get("likes"),
                "comments": v.get("comments"),
                "score": v.get("score", 0),
                "metrics_status": v.get("metrics_status", "unknown"),
            }
            for v in top_3
        ],
    }
    atomic_write_json(report_path, report)

    human_pillar = chosen_type.replace("_", " ").title()
    human_hook = chosen_hook.replace("_", " ").title()
    lines = [
        f"TODAY'S MANDATORY VIDEO PILLAR ({human_pillar}): {VIDEO_TYPES[chosen_type]}",
        f"TODAY'S MANDATORY SHOCKING HOOK ({human_hook}): {HOOK_STYLES[chosen_hook]}",
    ]
    if mem.get("do_rules"):
        lines.append("EVOLVING WINNING RULES (FOLLOW THESE):")
        lines.extend(f"  + {r}" for r in mem["do_rules"])
    if mem.get("avoid_rules"):
        lines.append("MISTAKES TO AVOID FROM PAST WEAK VIDEOS:")
        lines.extend(f"  - {r}" for r in mem["avoid_rules"])
    if mem.get("next_experiment"):
        lines.append(f"TODAY'S IMPROVEMENT EXPERIMENT: {mem['next_experiment']}")
    if viewer_questions:
        lines.append("AUDIENCE QUESTIONS FROM COMMENTS (great inspiration for today's Short):")
        lines.extend(f"  ? {q}" for q in viewer_questions[:3])
    if part2_target:
        lines.append(
            f"VIRAL PART-2 MODE: '{part2_target['topic']}' hit {part2_target.get('views', 0)} views! Make a sister Part-2 deep dive on a DIFFERENT angle."
        )

    return {
        "feedback_text": "\n".join(lines),
        "chosen_type": chosen_type,
        "best_type": best_type,
        "chosen_hook": chosen_hook,
        "best_hook": best_hook,
        "part2_target": part2_target,
        "totals": totals,
    }
