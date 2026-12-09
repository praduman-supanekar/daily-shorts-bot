"""Render a 1080x1920 Documentary Cinema Short via Remotion with word-to-word sync, rotating visual styles, & varied BGM/SFX."""

from __future__ import annotations

import json
import subprocess
import tempfile
import wave
from pathlib import Path
from typing import Any

import numpy as np

from src.generate_art import generate_scene_artworks
from src.utils import atomic_write_json, get_logger

logger = get_logger("render_marionette")


def _probe_duration(audio_path: Path) -> float:
    out = subprocess.check_output(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", str(audio_path),
        ],
        text=True,
    ).strip()
    return max(3.0, float(out))


def sync_scenes_to_narration(
    scenes: list[dict[str, Any]],
    captions: list[dict[str, Any]],
    duration: float,
) -> list[dict[str, Any]]:
    all_words: list[dict[str, Any]] = []
    for c in captions:
        for w in c.get("words", []):
            all_words.append(w)

    scene_word_counts = [len(str(s.get("narration", "")).split()) for s in scenes]
    total_scene_words = sum(scene_word_counts)

    synced: list[dict[str, Any]] = []
    if all_words and total_scene_words > 0:
        total_audio_words = len(all_words)
        cursor = 0
        for i, sc in enumerate(scenes):
            copy_sc = dict(sc)
            start_t = 0.0 if i == 0 else synced[-1]["endSec"]
            if i == len(scenes) - 1:
                end_t = round(duration, 3)
            else:
                share = max(1, round((scene_word_counts[i] / float(total_scene_words)) * total_audio_words))
                end_idx = min(total_audio_words - 1, cursor + share - 1)
                end_t = round(float(all_words[end_idx]["end"]), 3)
                end_t = max(start_t + 1.2, min(duration - 1.2, end_t))
                cursor = min(total_audio_words - 1, end_idx + 1)
            copy_sc["startSec"] = round(start_t, 3)
            copy_sc["endSec"] = round(end_t, 3)
            synced.append(copy_sc)
        return synced

    n = max(1, len(scenes))
    step = duration / float(n)
    for i, sc in enumerate(scenes):
        copy_sc = dict(sc)
        copy_sc["startSec"] = round(i * step, 3)
        copy_sc["endSec"] = round(duration if i == n - 1 else (i + 1) * step, 3)
        synced.append(copy_sc)
    return synced


def _add_sfx(buf: np.ndarray, start_sec: float, clip: np.ndarray, sr: int, gain: float) -> None:
    idx = int(start_sec * sr)
    if 0 <= idx < len(buf):
        end = min(len(buf), idx + len(clip))
        buf[idx:end] += clip[: end - idx] * gain


def build_sfx_wav(duration: float, scenes: list[dict[str, Any]], out_wav: Path, sr: int = 22050) -> Path:
    n = int((duration + 1.0) * sr)
    buf = np.zeros(n, dtype=np.float32)
    rng = np.random.default_rng(2026)

    wn = int(sr * 0.24)
    wt = np.linspace(0.0, 0.24, wn, endpoint=False, dtype=np.float32)
    whoosh = np.convolve(
        rng.normal(0.0, 1.0, wn).astype(np.float32),
        np.ones(15, dtype=np.float32) / 15.0,
        mode="same",
    ) * (np.sin(np.pi * wt / 0.24) ** 1.8)

    bn = int(sr * 0.55)
    bt = np.linspace(0.0, 0.55, bn, endpoint=False, dtype=np.float32)
    bell = (
        0.5 * np.sin(2.0 * np.pi * 880.0 * bt)
        + 0.3 * np.sin(2.0 * np.pi * 1318.5 * bt)
        + 0.2 * np.sin(2.0 * np.pi * 1760.0 * bt)
    ).astype(np.float32) * np.exp(-5.5 * bt)

    sn = int(sr * 0.28)
    st = np.linspace(0.0, 0.28, sn, endpoint=False, dtype=np.float32)
    slam = np.sin(2.0 * np.pi * np.cumsum(110.0 * np.exp(-14.0 * st) + 38.0) / float(sr)).astype(np.float32) * np.exp(-12.0 * st)

    bn_h = int(sr * 0.45)
    bt_h = np.linspace(0.0, 0.45, bn_h, endpoint=False, dtype=np.float32)
    hook_boom = np.sin(2.0 * np.pi * np.cumsum(92.0 * np.exp(-8.5 * bt_h) + 34.0) / float(sr)).astype(np.float32) * np.exp(-6.5 * bt_h)
    _add_sfx(buf, 0.02, hook_boom, sr, 0.85)
    _add_sfx(buf, 0.05, bell, sr, 0.25)
    twist_idx = max(3, int(len(scenes) * 0.62))
    for i, sc in enumerate(scenes):
        ts = float(sc.get("startSec", 0.0))
        stype = sc.get("scene_type", "")
        if i > 0 and i % 2 == 1:
            _add_sfx(buf, max(0.0, ts - 0.05), whoosh, sr, 0.32)
        if i == twist_idx:
            _add_sfx(buf, ts, hook_boom, sr, 0.72)
        if stype in ("gate_slam_trap", "puppet_fall_curse"):
            _add_sfx(buf, ts + 0.30, slam, sr, 0.72)
        elif stype in ("golden_gate_open", "receipt_reveal", "cta_finale"):
            _add_sfx(buf, ts + 0.12, bell, sr, 0.34)

    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes((np.clip(buf, -0.95, 0.95) * 32767).astype(np.int16).tobytes())
    return out_wav


def build_warm_bgm_wav(
    duration: float,
    out_wav: Path,
    twist_drop_sec: float | None = None,
    sr: int = 22050,
    bgm_mood: dict[str, Any] | None = None,
) -> Path:
    n = int((duration + 1.0) * sr)
    t = np.linspace(0.0, n / float(sr), n, endpoint=False, dtype=np.float32)
    bpm = float((bgm_mood or {}).get("bpm", 88.0))
    beat = 60.0 / max(60.0, bpm)
    chords = (bgm_mood or {}).get("chords") or [
        (73.42, [220.0, 261.63, 329.63]),
        (65.41, [196.0, 246.94, 293.66]),
        (58.27, [174.61, 220.0, 261.63]),
        (61.74, [164.81, 220.0, 293.66]),
    ]
    c_idx = (t / (beat * 4.0)).astype(np.int32) % len(chords)
    sub, pad = np.zeros(n, dtype=np.float32), np.zeros(n, dtype=np.float32)
    for ci, (bf, notes) in enumerate(chords):
        m = c_idx == ci
        if np.any(m):
            tm = t[m]
            sub[m] = 0.48 * np.sin(2.0 * np.pi * bf * tm) * np.exp(-2.2 * ((tm % (beat * 2.0)) / (beat * 2.0)))
            pad[m] = sum(0.18 * np.sin(2.0 * np.pi * f * tm) for f in notes) * (0.7 + 0.3 * np.sin(np.pi * tm))
    mix = np.convolve(sub + pad * 0.60, np.ones(11, dtype=np.float32) / 11.0, mode="same")

    # Dramatic 0.55s silence drop right before the twist for human-edited pacing feel
    if twist_drop_sec is not None and 2.0 < twist_drop_sec < duration - 2.0:
        d_start = int(max(0.0, twist_drop_sec - 0.55) * sr)
        d_end = int(min(duration, twist_drop_sec) * sr)
        ramp = int(0.04 * sr)
        if d_end > d_start + 2 * ramp:
            mix[d_start : d_start + ramp] *= np.linspace(1.0, 0.0, ramp, dtype=np.float32)
            mix[d_start + ramp : d_end - ramp] = 0.0
            mix[d_end - ramp : d_end] *= np.linspace(0.0, 1.0, ramp, dtype=np.float32)

    fade = min(n // 4, int(1.0 * sr))
    mix[:fade] *= np.linspace(0.0, 1.0, fade, dtype=np.float32)
    mix[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)
    mix = np.clip(mix / max(1e-5, float(np.max(np.abs(mix)))) * 0.85, -1.0, 1.0)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes((mix * 32767).astype(np.int16).tobytes())
    return out_wav


def validate_rendered_video(video_path: Path) -> dict[str, Any]:
    if not video_path.exists():
        raise FileNotFoundError(f"Rendered video missing: {video_path}")
    size_bytes = video_path.stat().st_size
    if size_bytes < 50_000:
        raise ValueError(f"Rendered video is too small ({size_bytes} bytes).")
    raw = subprocess.check_output(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration:stream=codec_type,width,height",
            "-of", "json", str(video_path),
        ],
        text=True,
    )
    info = json.loads(raw)
    streams = info.get("streams", [])
    has_video = any(s.get("codec_type") == "video" for s in streams)
    has_audio = any(s.get("codec_type") == "audio" for s in streams)
    duration = float(info.get("format", {}).get("duration", 0.0))
    if not has_video or not has_audio:
        raise ValueError(f"Rendered video missing stream (video={has_video}, audio={has_audio}).")
    if duration < 5.0 or duration > 98.0:
        raise ValueError(f"Rendered Short duration out of bounds: {duration:.2f}s.")
    return {"size_bytes": size_bytes, "duration": round(duration, 2), "has_video": has_video, "has_audio": has_audio}


def render_short_video(
    audio_path: Path,
    captions: list[dict[str, Any]],
    output_mp4: Path,
    badge_text: str,
    hook_headline: str,
    brand_tag: str,
    scenes: list[dict[str, Any]] | None = None,
    bgm_volume: float = 0.16,
    gl_renderer: str = "swangle",
    visual_style: dict[str, str] | None = None,
    bgm_mood: dict[str, Any] | None = None,
    **kwargs: Any,
) -> Path:
    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    repo_root = Path(__file__).resolve().parent.parent
    remotion_dir = repo_root / "remotion"
    public_dir = remotion_dir / "public"
    public_dir.mkdir(parents=True, exist_ok=True)

    duration = _probe_duration(audio_path)
    raw_scenes = scenes or [{"scene_type": "hero_closeup", "setting": "bank_street", "items": []}]
    synced_scenes = sync_scenes_to_narration(raw_scenes, captions, duration)
    synced_scenes = generate_scene_artworks(synced_scenes, public_dir / "art", steps=6, visual_style=visual_style)
    twist_idx = max(3, int(len(synced_scenes) * 0.62))
    twist_drop_sec = float(synced_scenes[twist_idx]["startSec"]) if len(synced_scenes) > twist_idx else None

    repo_bgm = repo_root / "bgm.mp3"
    tmp_bgm = None
    if repo_bgm.exists():
        bgm_in = repo_bgm
    else:
        tmp_bgm = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
        tmp_bgm.close()
        bgm_in = build_warm_bgm_wav(duration, Path(tmp_bgm.name), twist_drop_sec=twist_drop_sec, bgm_mood=bgm_mood)

    tmp_sfx = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    tmp_sfx.close()
    sfx_in = build_sfx_wav(duration, synced_scenes, Path(tmp_sfx.name))

    mixed_audio = public_dir / "mixed_audio.mp3"
    try:
        filter_complex = (
            f"[0:a]asplit=2[vo][vo_sc];"
            f"[1:a]volume={bgm_volume}[bg_raw];"
            f"[bg_raw][vo_sc]sidechaincompress=threshold=0.04:ratio=5:attack=25:release=250[bg_duck];"
            f"[2:a]volume=0.45[fx];"
            f"[vo][bg_duck][fx]amix=inputs=3:duration=first:dropout_transition=2[aout]"
        )
        subprocess.run(
            [
                "ffmpeg", "-y",
                "-i", str(audio_path),
                "-stream_loop", "-1", "-i", str(bgm_in),
                "-i", str(sfx_in),
                "-filter_complex", filter_complex,
                "-map", "[aout]",
                "-c:a", "libmp3lame", "-b:a", "192k",
                str(mixed_audio),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
    finally:
        if tmp_bgm and Path(tmp_bgm.name).exists():
            Path(tmp_bgm.name).unlink(missing_ok=True)
        if Path(tmp_sfx.name).exists():
            Path(tmp_sfx.name).unlink(missing_ok=True)

    props = {
        "durationSec": duration,
        "audioUrl": "mixed_audio.mp3",
        "hookHeadline": hook_headline,
        "locationStamp": str(kwargs.get("location_stamp", "")),
        "brandTag": brand_tag,
        "scenes": synced_scenes,
        "captions": captions,
    }
    props_file = remotion_dir / "render_props.json"
    atomic_write_json(props_file, props, create_backup=False)

    cmd = [
        "npx",
        "remotion",
        "render",
        "src/index.ts",
        "MoneyTrapShort3D",
        str(output_mp4.resolve()),
        f"--props={props_file.resolve()}",
        f"--gl={gl_renderer}",
    ]
    logger.info("Rendering %.1fs Documentary Short via Remotion...", duration)
    subprocess.run(cmd, cwd=str(remotion_dir), check=True)
    meta = validate_rendered_video(output_mp4)
    logger.info("Validated Short: %.2fs, %.2f MB", meta["duration"], meta["size_bytes"] / (1024 * 1024))
    return output_mp4
