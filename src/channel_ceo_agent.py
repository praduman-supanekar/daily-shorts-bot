"""Zero-Cost Autonomous AI Channel CEO Agent: audits live Shorts (Keep / Safe Rescue Re-title / Private or Delete) & tracks peak publish hours."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.anti_repetition import sanitize_title, sanitize_topic, validate_title_clean
from src.llm_router import call_llm_json
from src.upload_youtube import get_authenticated_service
from src.utils import atomic_write_json, get_logger, safe_read_json

logger = get_logger("ceo_agent")


def _parse_iso(ts: str) -> datetime | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _rewrite_rescue_title(old_title: str, topic: str) -> str | None:
    """Use Gemini-First -> Groq Auto-Fallback router to craft a clean rescue title.

    Returns None (skip retitle) if LLM is unavailable or output fails cleanliness check —
    NEVER corrupts live YouTube titles with raw snake_case slugs or broken templates.
    """
    if not (os.environ.get("GEMINI_API_KEY", "").strip() or os.environ.get("GROQ_API_KEY", "").strip()):
        logger.warning("[CEO] No LLM API key available for rescue retitle — keeping existing title safely.")
        return None

    clean_topic = sanitize_topic(topic, title=old_title)
    prompt = (
        f"You are a viral YouTube Shorts documentary title optimizer for @PanchamDocs.\n"
        f"Old underperforming title: {old_title}\n"
        f"Story subject: {clean_topic}\n"
        f"Write ONE sharper, high-curiosity, honest American-English YouTube Shorts title "
        f"(max 62 chars + ' #Shorts' at the end).\n"
        f"STRICT RULES:\n"
        f"- NEVER use underscores or snake_case slugs (no real_survival_miracles, etc.).\n"
        f"- NEVER use 'STOP Falling For This ... Trap!'.\n"
        f"Return ONLY valid JSON: {{\"title\": \"...\"}}"
    )
    try:
        res = call_llm_json(
            system_prompt="You are a YouTube Shorts documentary title specialist. Return ONLY valid JSON.",
            user_prompt=prompt,
            temperature=0.75,
            max_tokens=180,
            tag="ceo_rescue_title",
        )
        candidate = sanitize_title(str(res.get("title", "")))
        ok, reason = validate_title_clean(candidate)
        if not ok:
            logger.warning("[CEO] Rescue title rejected (%s): %s", reason, candidate)
            return None
        if candidate.lower() == (old_title or "").strip().lower():
            return None
        return candidate
    except Exception as exc:
        logger.warning("[CEO] Rescue title LLM skipped safely (%s) — keeping existing title.", exc)
        return None


def evaluate_video_lifecycle(
    video: dict[str, Any],
    now_utc: datetime,
    rescue_after_days: int = 7,
    flop_after_days: int = 14,
    min_views_threshold: int = 100,
    flop_action: str = "private",
) -> tuple[str, str]:
    """Decide KEEP, RESCUE_RETITLE, PRIVATE_FLOP, or DELETE_FLOP based on age and verified metrics."""
    if video.get("ceo_status") in ("privated", "deleted"):
        return "SKIP", "already_archived"
    if video.get("metrics_status") not in ("api_ok", "fallback_ok"):
        return "KEEP", "metrics_unavailable_safe_keep"

    uploaded_dt = _parse_iso(str(video.get("uploaded_at", "")))
    if not uploaded_dt:
        return "KEEP", "missing_upload_timestamp"

    age_days = (now_utc - uploaded_dt).total_seconds() / 86400.0
    if age_days < 2.0:
        return "KEEP", "under_48h_algorithm_window"

    views = int(video.get("views") or 0)
    likes = int(video.get("likes") or 0)
    comments = int(video.get("comments") or 0)

    if views >= min_views_threshold or likes >= 5 or comments >= 2:
        return "KEEP", f"healthy_performance(views={views},likes={likes})"

    if age_days >= flop_after_days and (video.get("rescued_at") or views < min_views_threshold):
        action = "DELETE_FLOP" if str(flop_action).lower() == "delete" else "PRIVATE_FLOP"
        return action, f"age={age_days:.1f}d_low_views({views})"

    if age_days >= rescue_after_days and not video.get("rescued_at"):
        return "RESCUE_RETITLE", f"age={age_days:.1f}d_low_views({views})_trying_title_rescue"

    return "KEEP", f"monitoring(age={age_days:.1f}d,views={views})"


def recommend_peak_hour_utc(videos: list[dict[str, Any]]) -> dict[str, Any]:
    """Identify the highest-performing UTC upload hour from past measured Shorts."""
    buckets: dict[int, list[int]] = {}
    for v in videos:
        if v.get("metrics_status") not in ("api_ok", "fallback_ok"):
            continue
        dt = _parse_iso(str(v.get("uploaded_at", "")))
        if not dt:
            continue
        buckets.setdefault(dt.hour, []).append(int(v.get("views") or 0))

    if not buckets:
        return {"best_hour_utc": 0, "note": "Default 00:30 UTC (6:00 AM IST) — gathering more hour data."}

    best_h = max(buckets, key=lambda h: sum(buckets[h]) / float(len(buckets[h])))
    avg_v = round(sum(buckets[best_h]) / float(len(buckets[best_h])), 1)
    return {
        "best_hour_utc": best_h,
        "avg_views": avg_v,
        "note": f"Best measured upload hour: {best_h:02d}:00 UTC (avg {avg_v} views)",
    }


def run_ceo_channel_audit(
    videos: list[dict[str, Any]],
    decisions_path: Path,
    ceo_config: dict[str, Any] | None = None,
    dry_run: bool = False,
    youtube_client: Any = None,
) -> dict[str, Any]:
    """Execute daily autonomous channel management: rescue weak titles safely, archive/delete dead 14d+ flops, log all decisions."""
    cfg = ceo_config or {}
    if not bool(cfg.get("enabled", True)):
        return {"actions": [], "summary": "CEO Agent disabled in config.", "peak_hour": recommend_peak_hour_utc(videos)}

    rescue_days = int(cfg.get("rescue_after_days", 7))
    flop_days = int(cfg.get("flop_after_days", 14))
    min_views = int(cfg.get("min_views_threshold", 100))
    flop_action = str(cfg.get("flop_action", "private")).strip().lower()
    max_actions = int(cfg.get("max_actions_per_run", 3))

    now_utc = datetime.now(timezone.utc)
    actions_taken: list[dict[str, Any]] = []
    yt = youtube_client

    for v in videos:
        if len(actions_taken) >= max_actions:
            break
        vid = str(v.get("video_id", "")).strip()
        if not vid:
            continue

        decision, reason = evaluate_video_lifecycle(
            v,
            now_utc=now_utc,
            rescue_after_days=rescue_days,
            flop_after_days=flop_days,
            min_views_threshold=min_views,
            flop_action=flop_action,
        )
        if decision in ("KEEP", "SKIP"):
            continue

        if dry_run:
            actions_taken.append({"video_id": vid, "action": f"DRY_RUN:{decision}", "reason": reason})
            logger.info("[CEO Dry-Run] Would execute %s on %s (%s)", decision, vid, reason)
            continue

        if yt is None:
            try:
                yt = get_authenticated_service()
            except Exception as exc:
                logger.warning("CEO Agent YouTube auth unavailable (%s); skipping live actions.", exc)
                break

        try:
            if decision == "RESCUE_RETITLE":
                new_title = _rewrite_rescue_title(str(v.get("title", "")), str(v.get("topic", "")))
                if not new_title:
                    logger.info("[CEO] Skipped rescue retitle for %s (no clean upgrade generated).", vid)
                    continue
                cur = yt.videos().list(part="snippet", id=vid).execute()
                items = cur.get("items", [])
                if items:
                    sn = items[0]["snippet"]
                    sn["title"] = new_title
                    yt.videos().update(part="snippet", body={"id": vid, "snippet": sn}).execute()
                    v["title"] = new_title
                    v["rescued_at"] = now_utc.isoformat()
                    actions_taken.append({"video_id": vid, "action": "RESCUE_RETITLE", "new_title": new_title, "reason": reason})
                    logger.info("[CEO] Rescued %s with new title: %s", vid, new_title)

            elif decision == "PRIVATE_FLOP":
                yt.videos().update(
                    part="status",
                    body={"id": vid, "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False}},
                ).execute()
                v["privacy_status"] = "private"
                v["ceo_status"] = "privated"
                v["ceo_action_at"] = now_utc.isoformat()
                actions_taken.append({"video_id": vid, "action": "PRIVATED_FLOP", "reason": reason})
                logger.info("[CEO] Moved flopped Short %s to PRIVATE (%s)", vid, reason)

            elif decision == "DELETE_FLOP":
                yt.videos().delete(id=vid).execute()
                v["privacy_status"] = "deleted"
                v["ceo_status"] = "deleted"
                v["ceo_action_at"] = now_utc.isoformat()
                actions_taken.append({"video_id": vid, "action": "DELETED_FLOP", "reason": reason})
                logger.info("[CEO] Permanently deleted flopped Short %s (%s)", vid, reason)

        except Exception as exc:
            logger.warning("[CEO] Action %s failed on %s: %s", decision, vid, exc)

    peak = recommend_peak_hour_utc(videos)
    summary = (
        f"CEO Audit: {len(actions_taken)} action(s) taken | {peak['note']}"
        if actions_taken
        else f"CEO Audit: All live Shorts healthy/within 48h-14d window | {peak['note']}"
    )

    log_data = safe_read_json(decisions_path, {"runs": []})
    runs = list(log_data.get("runs", []))
    runs.append({"at": now_utc.isoformat(), "actions": actions_taken, "peak_hour": peak})
    atomic_write_json(decisions_path, {"runs": runs[-60:]})

    return {"actions": actions_taken, "summary": summary, "peak_hour": peak}
