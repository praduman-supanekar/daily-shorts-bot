"""Anti-Slop Multi-Style Cinema Art Engine (Apache 2.0 Commercial-Safe, Rotating Episode Styles + 3-Account Cloudflare Auto-Failover)."""

from __future__ import annotations

import base64
import json
import os
import random as _mood_rng
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from src.utils import get_logger

logger = get_logger("flux_art")

EPISODE_COLOR_MOODS = [
    "dramatic amber and deep teal cinematic lighting, golden rim highlights",
    "cold midnight cobalt blue and silver moonlight chiaroscuro lighting",
    "warm sepia documentary glow with emerald shadow accents",
    "intense crimson-orange sunset contrast with slate-blue shadows",
    "crisp museum spotlighting with rich violet and gold atmospheric depth",
]

DEFAULT_STYLE_SUFFIX = (
    "photorealistic 35mm documentary cinema frame, authentic film grain, natural tungsten and deep teal lighting, "
    "shallow depth of field, crystal-clear visual storytelling, vertical 9:16 framing, "
    "strictly no text, no letters, no signs, no watermark, no collage"
)


class CloudflareQuotaExhausted(RuntimeError):
    """Raised when a Cloudflare account hits its daily 10,000-Neuron free limit."""


def _get_cloudflare_accounts() -> list[tuple[str, str, str]]:
    accounts: list[tuple[str, str, str]] = []
    for idx, suffix in enumerate(("", "_2", "_3"), start=1):
        acc = os.environ.get(f"CLOUDFLARE_ACCOUNT_ID{suffix}", "").strip()
        tok = os.environ.get(f"CLOUDFLARE_API_TOKEN{suffix}", "").strip()
        if acc and tok:
            accounts.append((f"Cloudflare#{idx}", acc, tok))
    return accounts


def _call_flux1_schnell(account_id: str, api_token: str, prompt: str, steps: int = 6) -> bytes:
    url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/@cf/black-forest-labs/flux-1-schnell"
    payload = json.dumps({"prompt": prompt[:1800], "steps": max(4, min(8, steps))}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Authorization": f"Bearer {api_token}",
            "Content-Type": "application/json",
            "User-Agent": "daily-shorts-bot/16.5",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read()
            if "image/" in resp.headers.get("Content-Type", ""):
                return raw
            data = json.loads(raw.decode("utf-8"))
            b64_img = (data.get("result") or {}).get("image") or data.get("image")
            if not b64_img:
                raise RuntimeError(f"Cloudflare FLUX returned no image: {str(data)[:220]}")
            return base64.b64decode(b64_img)
    except urllib.error.HTTPError as err:
        err_body = err.read().decode("utf-8", errors="ignore")[:350]
        low = err_body.lower()
        if err.code == 429 and ("10,000" in low or "daily free allocation" in low or "4006" in low or "3036" in low):
            raise CloudflareQuotaExhausted(f"Daily 10,000 free Neurons exhausted: {err_body}") from err
        raise RuntimeError(f"HTTP {err.code}: {err_body}") from err


def generate_scene_artworks(
    scenes: list[dict[str, Any]],
    art_dir: Path,
    steps: int = 6,
    visual_style: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    if art_dir.exists():
        for old in art_dir.glob("scene_*"):
            old.unlink(missing_ok=True)
    art_dir.mkdir(parents=True, exist_ok=True)

    accounts = _get_cloudflare_accounts()
    if not accounts:
        raise RuntimeError("Cloudflare credentials missing! Refusing to use random stock photos.")

    style_suffix = (visual_style or {}).get("prompt_suffix") or DEFAULT_STYLE_SUFFIX
    episode_mood = _mood_rng.choice(EPISODE_COLOR_MOODS)
    logger.info(
        "Generating %d scenes with style='%s' | mood='%s'",
        len(scenes),
        (visual_style or {}).get("id", "default_35mm"),
        episode_mood[:48],
    )

    active_acc_idx = 0
    consecutive_429 = 0
    eff_steps = min(6, max(4, steps))
    enriched: list[dict[str, Any]] = []

    for idx, sc in enumerate(scenes):
        copy_sc = dict(sc)
        base_prompt = str(sc.get("image_prompt") or sc.get("narration") or "cinematic documentary scene").strip()
        full_prompt = f"{base_prompt}, {episode_mood}, {style_suffix}"
        fname = f"scene_{idx:02d}.jpg"
        dest = art_dir / fname

        img_bytes: bytes | None = None
        source_label = ""

        while active_acc_idx < len(accounts) and img_bytes is None:
            acc_label, acc_id, acc_tok = accounts[active_acc_idx]
            if idx > 0:
                time.sleep(1.5)

            switched = False
            for attempt_idx, wait_s in enumerate((6.0, 14.0, 0.0), start=1):
                try:
                    use_steps = eff_steps if attempt_idx == 1 else 4
                    raw = _call_flux1_schnell(acc_id, acc_tok, full_prompt, steps=use_steps)
                    if len(raw) < 8_000:
                        raise ValueError("Generated image too small")
                    img_bytes = raw
                    source_label = f"{acc_label} FLUX ({use_steps}-step)"
                    consecutive_429 = 0
                    break
                except CloudflareQuotaExhausted as qexc:
                    logger.warning("[%s] %s — switching to next Cloudflare account!", acc_label, qexc)
                    active_acc_idx += 1
                    consecutive_429 = 0
                    switched = True
                    break
                except Exception as exc:
                    if "429" in str(exc):
                        consecutive_429 += 1
                        if consecutive_429 >= 3:
                            logger.warning("[%s] Repeated 429 — switching to next Cloudflare account!", acc_label)
                            active_acc_idx += 1
                            consecutive_429 = 0
                            switched = True
                            break
                    if wait_s > 0:
                        logger.warning("[%s] Scene %d/%d retry in %.0fs (%s)", acc_label, idx + 1, len(scenes), wait_s, exc)
                        time.sleep(wait_s)
                    else:
                        logger.warning("[%s] Scene %d/%d failed: %s", acc_label, idx + 1, len(scenes), exc)
            if not switched:
                break

        if img_bytes:
            dest.write_bytes(img_bytes)
            copy_sc["imageSrc"] = f"art/{fname}"
            copy_sc["art_source"] = "ai_flux"
            logger.info("Scene %d/%d ready via %s -> %s (%.1f KB)", idx + 1, len(scenes), source_label, fname, len(img_bytes) / 1024.0)
        else:
            copy_sc["art_source"] = "missing"
            logger.error("Scene %d/%d AI generation failed across all %d Cloudflare account(s).", idx + 1, len(scenes), len(accounts))
        enriched.append(copy_sc)

    return enriched
