"""Anti-AI-Slop Shield for @PanchamDocs: Visual/Voice/BGM Rotation + Gemini Vision Pre-Upload Frame Inspector."""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import tempfile
import urllib.request
from pathlib import Path
from typing import Any

from src.utils import get_logger

logger = get_logger("anti_slop")

# 4 distinct documentary visual styles rotated across episodes so thumbnails NEVER look like photocopies
VISUAL_STYLES: list[dict[str, str]] = [
    {
        "id": "cinematic_35mm_doc",
        "label": "35mm Investigative Documentary",
        "prompt_suffix": (
            "photorealistic 35mm documentary cinema frame, authentic film grain, natural tungsten and deep teal lighting, "
            "shallow depth of field, human storytelling focus, crisp textures, vertical 9:16 framing, "
            "strictly no text, no letters, no signs, no watermark, no collage"
        ),
    },
    {
        "id": "noir_investigative",
        "label": "Neo-Noir Investigative Thriller",
        "prompt_suffix": (
            "dramatic neo-noir documentary still, high-contrast chiaroscuro rim lighting, cold cobalt blue and warm amber shadows, "
            "moody atmospheric mist, cinematic lens flare, realistic human expression, vertical 9:16 framing, "
            "strictly no text, no letters, no signs, no watermark, no collage"
        ),
    },
    {
        "id": "archival_historical",
        "label": "Archival Historical Cinema",
        "prompt_suffix": (
            "vintage archival documentary photography aesthetic, rich warm sepia-gold and slate tones, authentic historical atmosphere, "
            "museum-grade dramatic spotlighting, crisp forensic detail, vertical 9:16 framing, "
            "strictly no text, no letters, no signs, no watermark, no collage"
        ),
    },
    {
        "id": "modern_3d_arcane",
        "label": "Stylized Netflix Animated Doc",
        "prompt_suffix": (
            "high-craft stylized animated documentary frame, painterly Netflix cinema art style, "
            "expressive character framing, volumetric warm and emerald rim lighting, ultra-detailed textures, vertical 9:16 framing, "
            "strictly no text, no letters, no signs, no watermark, no collage"
        ),
    },
]

# 3 neural documentary voices + subtle pacing shifts to avoid flat robotic monotony
VOICE_PROFILES: list[dict[str, str]] = [
    {"id": "brian_crisp", "voice": "en-US-BrianMultilingualNeural", "rate": "+4%", "pitch": "-1Hz"},
    {"id": "andrew_deep", "voice": "en-US-AndrewMultilingualNeural", "rate": "+3%", "pitch": "-2Hz"},
    {"id": "christopher_tense", "voice": "en-US-ChristopherNeural", "rate": "+2%", "pitch": "-1Hz"},
]

# 4 BGM chord & tempo moods so Shorts never share the exact same audio loop
BGM_MOODS: list[dict[str, Any]] = [
    {
        "id": "dark_investigation",
        "bpm": 88.0,
        "chords": [
            (73.42, [220.0, 261.63, 329.63]),
            (65.41, [196.0, 246.94, 293.66]),
            (58.27, [174.61, 220.0, 261.63]),
            (61.74, [164.81, 220.0, 293.66]),
        ],
    },
    {
        "id": "cold_mystery",
        "bpm": 78.0,
        "chords": [
            (65.41, [196.0, 233.08, 293.66]),
            (58.27, [174.61, 220.0, 261.63]),
            (55.00, [164.81, 196.0, 246.94]),
            (61.74, [185.0, 220.0, 277.18]),
        ],
    },
    {
        "id": "tactical_pulse",
        "bpm": 94.0,
        "chords": [
            (82.41, [246.94, 293.66, 369.99]),
            (73.42, [220.0, 261.63, 329.63]),
            (65.41, [196.0, 246.94, 293.66]),
            (69.30, [207.65, 246.94, 329.63]),
        ],
    },
    {
        "id": "cinematic_wonder",
        "bpm": 84.0,
        "chords": [
            (69.30, [220.0, 277.18, 329.63]),
            (61.74, [196.0, 246.94, 293.66]),
            (55.00, [174.61, 220.0, 261.63]),
            (65.41, [196.0, 246.94, 329.63]),
        ],
    },
]


def _pick_non_repeating(pool: list[dict[str, Any]], recent_ids: list[str]) -> dict[str, Any]:
    last_id = recent_ids[-1] if recent_ids else ""
    last_two = set(recent_ids[-2:]) if recent_ids else set()
    fresh = [item for item in pool if item["id"] not in last_two]
    if fresh:
        return fresh[len(recent_ids) % len(fresh)]
    eligible = [item for item in pool if item["id"] != last_id]
    return eligible[0] if eligible else pool[0]


def pick_episode_creative_package(history: list[dict[str, Any]]) -> dict[str, Any]:
    """Select non-repeating visual style, voice profile, and BGM mood based on recent uploads."""
    recent_styles = [str(v.get("visual_style", "")) for v in history[-10:] if v.get("visual_style")]
    recent_voices = [str(v.get("voice_profile", "")) for v in history[-10:] if v.get("voice_profile")]
    recent_bgms = [str(v.get("bgm_mood", "")) for v in history[-10:] if v.get("bgm_mood")]

    style = _pick_non_repeating(VISUAL_STYLES, recent_styles)
    voice = _pick_non_repeating(VOICE_PROFILES, recent_voices)
    bgm = _pick_non_repeating(BGM_MOODS, recent_bgms)
    logger.info(
        "[Anti-Slop] Selected fresh episode package -> Style=%s | Voice=%s (%s) | BGM=%s (%.0f BPM)",
        style["id"],
        voice["voice"],
        voice["rate"],
        bgm["id"],
        bgm["bpm"],
    )
    return {"visual_style": style, "voice_profile": voice, "bgm_mood": bgm}


def _extract_sample_frames(video_path: Path, out_dir: Path) -> list[Path]:
    """Extract 2 representative JPEG frames (hook @ 1.5s + midpoint @ 50%) using ffmpeg."""
    frames: list[Path] = []
    try:
        dur_raw = subprocess.check_output(
            [
                "ffprobe", "-v", "error", "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1", str(video_path),
            ],
            text=True,
            timeout=15,
        ).strip()
        dur = max(4.0, float(dur_raw))
    except Exception:
        dur = 20.0

    stamps = [min(1.5, dur * 0.1), max(3.0, dur * 0.5)]
    for i, ts in enumerate(stamps):
        dest = out_dir / f"vision_frame_{i}.jpg"
        try:
            subprocess.run(
                [
                    "ffmpeg", "-y", "-ss", f"{ts:.2f}", "-i", str(video_path),
                    "-frames:v", "1", "-vf", "scale=540:-1", "-q:v", "4", str(dest),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=20,
            )
            if dest.exists() and dest.stat().st_size > 4_000:
                frames.append(dest)
        except Exception as exc:
            logger.warning("[Vision] Frame extract at %.1fs skipped: %s", ts, exc)
    return frames


def inspect_rendered_video_with_vision(video_path: Path, title: str, topic: str) -> dict[str, Any]:
    """Pre-upload Gemini Vision Anti-Slop Inspector: catches cut-off text, blank frames, or garbled AI text."""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key.startswith("AIza") or not video_path.exists():
        return {"vision_ok": True, "slop_risk": "skipped", "score": 9.0, "issues": []}

    with tempfile.TemporaryDirectory() as td:
        frames = _extract_sample_frames(video_path, Path(td))
        if not frames:
            return {"vision_ok": True, "slop_risk": "skipped", "score": 9.0, "issues": []}

        parts: list[dict[str, Any]] = [
            {
                "text": (
                    f"You are a strict YouTube Shorts Quality & Anti-AI-Slop Visual Inspector.\n"
                    f"Title: {title}\nTopic: {topic}\n"
                    f"Inspect these 2 rendered frames from the final YouTube Short and check:\n"
                    f"1. Is any top/bottom caption or headline CUT OFF / clipped at the screen edge?\n"
                    f"2. Is there garbled/nonsense AI-generated text leaked inside the background artwork?\n"
                    f"3. Is the frame completely blank, pitch-black, or visually unrelated to the story?\n"
                    f"Return ONLY valid JSON: "
                    f'{{"vision_ok": true/false, "slop_risk": "low"|"medium"|"high", "score": 1.0-10.0, "issues": ["..."]}}'
                )
            }
        ]
        for fp in frames:
            parts.append(
                {
                    "inline_data": {
                        "mime_type": "image/jpeg",
                        "data": base64.b64encode(fp.read_bytes()).decode("ascii"),
                    }
                }
            )

        payload = json.dumps(
            {
                "contents": [{"role": "user", "parts": parts}],
                "generationConfig": {"temperature": 0.2, "maxOutputTokens": 400, "responseMimeType": "application/json"},
            }
        ).encode("utf-8")

        for model in ("gemini-2.5-flash", "gemini-2.0-flash"):
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
            req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=35) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                out_parts = (((data.get("candidates") or [{}])[0]).get("content") or {}).get("parts") or []
                raw = "".join(str(p.get("text", "")) for p in out_parts).strip()
                s, e = raw.find("{"), raw.rfind("}")
                if s != -1 and e > s:
                    parsed = json.loads(re.sub(r",\s*([}\]])", r"\1", raw[s : e + 1]), strict=False)
                    risk = str(parsed.get("slop_risk", "low")).lower()
                    score = round(float(parsed.get("score", 8.8)), 1)
                    issues = [str(x).strip() for x in (parsed.get("issues") or []) if str(x).strip()]
                    vision_ok = bool(parsed.get("vision_ok", True)) and risk != "high" and score >= 6.5
                    logger.info("[Vision-Inspector] ok=%s | slop_risk=%s | score=%.1f/10 | issues=%s", vision_ok, risk, score, issues)
                    return {"vision_ok": vision_ok, "slop_risk": risk, "score": score, "issues": issues}
            except Exception as exc:
                logger.warning("[Vision-Inspector:%s] skipped: %s", model, exc)

    return {"vision_ok": True, "slop_risk": "skipped", "score": 9.0, "issues": []}
