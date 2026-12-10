"""Automated test suite for PanchamDocs v16.5 (Anti-AI-Slop Shield + Anti-Repetition + Title Sanitizer + Pillar Rotation)."""

import os
import tempfile
import unittest
from pathlib import Path

from src.analyze_performance import HOOK_STYLES, VIDEO_TYPES, _pick_winner_bandit
from src.anti_repetition import (
    build_strict_ban_prompt,
    check_repetition,
    format_ceo_directives_prompt,
    sanitize_title,
    sanitize_topic,
    validate_title_clean,
)
from src.anti_slop_engine import (
    inspect_rendered_video_with_vision,
    pick_episode_creative_package,
)
from src.channel_ceo_agent import _rewrite_rescue_title
from src.generate_art import _get_cloudflare_accounts
from src.generate_voice import _attach_punctuation
from src.scene_director import direct_scenes_for_script, split_into_fast_beats
from src.stage_managers import (
    TEN_SPECIALIST_CRITICS,
    review_audio_captions_stage,
    review_scenes_stage,
    review_script_stage,
)


class TestV165PanchamDocsAntiSlop(unittest.TestCase):
    def test_documentary_pillars_and_hooks_have_no_finance_leaks(self):
        self.assertEqual(len(VIDEO_TYPES), 5)
        self.assertNotIn("dollar_shock", HOOK_STYLES)
        self.assertIn("moment_of_crisis", HOOK_STYLES)

    def test_fast_cut_splitter_breaks_long_sentences_into_rapid_beats(self):
        script = " ".join(
            [
                "At 3:07 AM in Boston, two thieves disguised as police officers knocked on the museum side door and tricked the guard.",
                "Inside the quiet gallery, they sliced thirteen priceless paintings straight out of their heavy golden frames before vanishing.",
                "For thirty years, the empty frames have hung on the exact same walls while investigators chased leads across three continents.",
                "One tiny clue on a forgotten security log hinted an insider unlocked the rear alley gate twenty minutes earlier.",
                "Could you have spotted the disguise in the dark? Comment YES or NO and subscribe for more untold true stories!",
            ]
        )
        beats = split_into_fast_beats(script, max_words_per_beat=11)
        self.assertGreaterEqual(len(beats), 10)
        scenes = direct_scenes_for_script(script, "Boston Museum Heist")
        self.assertTrue(review_scenes_stage(scenes)["approved"])

    def test_strict_managers_and_caption_integrity(self):
        self.assertEqual(len(TEN_SPECIALIST_CRITICS), 10)
        self.assertFalse(review_script_stage({"script": "Hey guys today we talk about history."})["approved"])
        ev = [{"word": w, "start": 0.0, "end": 0.2} for w in ["At", "midnight", "without", "warning"]]
        self.assertEqual([x["word"] for x in _attach_punctuation(ev, "At midnight—without warning.")], ["At", "midnight", "without", "warning."])
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "a.mp3"
            f.write_bytes(b"0" * 30_000)
            dup = [{"text": "NO NO", "words": [{"word": "NO"}, {"word": "NO"}]}] * 14
            self.assertFalse(review_audio_captions_stage(f, dup)["approved"])

    def test_visual_evolution_agents_boost_detail_and_evolve_memory(self):
        from src.visual_evolution_agents import (
            enhance_scenes_with_visual_agents,
            evolve_visual_memory_after_run,
            load_visual_memory,
            score_prompt_detail_level,
        )

        low_score, missing = score_prompt_detail_level("A man standing in a room")
        self.assertLess(low_score, 6)
        self.assertTrue(len(missing) >= 3)

        with tempfile.TemporaryDirectory() as td:
            vmem = Path(td) / "visual_memory.json"
            upgraded = enhance_scenes_with_visual_agents(
                [{"scene_number": 1, "narration": "He opened the vault.", "image_prompt": "A man opening a vault"}],
                "Museum Heist",
                vmem,
            )
            new_score, _ = score_prompt_detail_level(upgraded[0]["image_prompt"])
            self.assertGreaterEqual(new_score, 8)

            evolved = evolve_visual_memory_after_run(vmem, "Museum Heist", 9.1, "Crisp lighting")
            self.assertEqual(evolved["generation"], 2)
            self.assertEqual(load_visual_memory(vmem)["generation"], 2)

    def test_sherpa_everest_and_near_duplicates_are_hard_blocked(self):
        hist = [
            {"topic": "6 Days Lost in Everest Death Zone", "title": "Sherpa Survives 6 Days in Everest Blizzard Miracle #Shorts"},
            {"topic": "1990 Boston Gardner Art Heist", "title": "The 500 Million Boston Museum Art Heist #Shorts"},
        ]
        is_dup, reason = check_repetition(
            "Sherpa Rescue on Everest",
            "2-Inch Bolt That Saved a Sherpa on Everest #Shorts",
            used_topics=[],
            history=hist,
        )
        self.assertTrue(is_dup)
        self.assertIn("hard_cooldown_entity", reason)

        is_dup2, reason2 = check_repetition(
            "Boston Museum Stolen Paintings",
            "How Thieves Stole Paintings From Boston Museum #Shorts",
            used_topics=[],
            history=hist,
        )
        self.assertTrue(is_dup2)
        self.assertIn("entity_overlap", reason2)

        is_dup3, _ = check_repetition(
            "1972 Andes Flight 571 Survival",
            "How 16 Passengers Survived 72 Days in the Frozen Andes #Shorts",
            used_topics=[],
            history=hist,
        )
        self.assertFalse(is_dup3)

    def test_title_sanitizer_blocks_raw_snake_case_and_trap_template(self):
        bad1 = "STOP Falling For This real_survival_miracles Trap! #Shorts"
        bad2 = "STOP Falling For This fbi_psychology_power Trap! #Shorts"
        self.assertFalse(validate_title_clean(bad1)[0])
        self.assertFalse(validate_title_clean(bad2)[0])

        cleaned = sanitize_title(bad1, fallback_headline="How One Pilot Landed Without Engines")
        self.assertTrue(validate_title_clean(cleaned)[0])
        self.assertNotIn("_", cleaned)
        self.assertTrue(cleaned.endswith("#Shorts"))

        clean_topic = sanitize_topic("real_survival_miracles", title="Pilot Landed Without Engines #Shorts")
        self.assertNotIn("_", clean_topic)

    def test_pillar_rotation_never_repeats_same_pillar_twice_in_a_row(self):
        scores = {k: [10.0] for k in VIDEO_TYPES}
        scores["real_survival_miracles"] = [9999.0]
        for _ in range(25):
            picked, _ = _pick_winner_bandit(
                list(VIDEO_TYPES.keys()),
                scores,
                exploit_prob=0.95,
                recent_used=["real_survival_miracles"],
            )
            self.assertNotEqual(picked, "real_survival_miracles")

    def test_ceo_rescue_retitle_never_outputs_broken_trap_fallback_when_offline(self):
        old_g = os.environ.pop("GEMINI_API_KEY", None)
        old_q = os.environ.pop("GROQ_API_KEY", None)
        try:
            res = _rewrite_rescue_title("Old Clean Title #Shorts", "real_survival_miracles")
            self.assertIsNone(res)
        finally:
            if old_g is not None:
                os.environ["GEMINI_API_KEY"] = old_g
            if old_q is not None:
                os.environ["GROQ_API_KEY"] = old_q

    def test_ceo_directives_and_ban_prompt_formatting(self):
        directives = {
            "banned_topics": ["Titanic Submersible"],
            "avoid_lessons": ["Avoid repeating Everest stories"],
            "winner_hooks": ["Open with exact clock time"],
            "radar_hint": "Cold War submarine espionage",
        }
        prompt_txt = format_ceo_directives_prompt(directives)
        self.assertIn("Titanic Submersible", prompt_txt)
        self.assertIn("Cold War submarine espionage", prompt_txt)
        ban_txt = build_strict_ban_prompt([], [], directives)
        self.assertIn("everest", ban_txt.lower())
        self.assertIn("sherpa", ban_txt.lower())

    def test_anti_slop_creative_package_rotates_style_voice_and_bgm(self):
        hist = [
            {
                "visual_style": "cinematic_35mm_doc",
                "voice_profile": "brian_crisp",
                "bgm_mood": "dark_investigation",
            },
            {
                "visual_style": "noir_investigative",
                "voice_profile": "andrew_deep",
                "bgm_mood": "cold_mystery",
            },
        ]
        pkg = pick_episode_creative_package(hist)
        self.assertNotIn(pkg["visual_style"]["id"], {"cinematic_35mm_doc", "noir_investigative"})
        self.assertEqual(pkg["voice_profile"]["id"], "christopher_tense")
        self.assertNotIn(pkg["bgm_mood"]["id"], {"dark_investigation", "cold_mystery"})

    def test_vision_inspector_graceful_skip_when_offline(self):
        old_g = os.environ.pop("GEMINI_API_KEY", None)
        try:
            res = inspect_rendered_video_with_vision(Path("/nonexistent/video.mp4"), "Test #Shorts", "Test Topic")
            self.assertTrue(res["vision_ok"])
            self.assertEqual(res["slop_risk"], "skipped")
        finally:
            if old_g is not None:
                os.environ["GEMINI_API_KEY"] = old_g

    def test_three_cloudflare_accounts_supported(self):
        backup = {k: os.environ.get(k) for k in (
            "CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN",
            "CLOUDFLARE_ACCOUNT_ID_2", "CLOUDFLARE_API_TOKEN_2",
            "CLOUDFLARE_ACCOUNT_ID_3", "CLOUDFLARE_API_TOKEN_3",
        )}
        try:
            for suf in ("", "_2", "_3"):
                os.environ[f"CLOUDFLARE_ACCOUNT_ID{suf}"] = f"acc{suf}"
                os.environ[f"CLOUDFLARE_API_TOKEN{suf}"] = f"tok{suf}"
            accs = _get_cloudflare_accounts()
            self.assertEqual(len(accs), 3)
        finally:
            for k, v in backup.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


    def test_v166_sweet_spot_word_cap_and_no_subscribe_outro(self):
        from src.generate_script import _trim_script_words
        from src.stage_managers import _check_script_hard_rules

        long_script = " ".join(["Word"] * 190) + "."
        trimmed = _trim_script_words(long_script)
        self.assertLessEqual(len(trimmed.split()), 140)

        good_script = (
            "At 3:07 AM in Boston, two fake police officers knocked on a museum side door and walked out with five hundred million dollars in art. "
            "Security guards followed every protocol on paper, except one detail did not match the night log. "
            "Inside the Dutch Room, the thieves spent eighty-one minutes calmly cutting thirteen paintings from their heavy gold frames while ignoring even more expensive masterpieces right beside them. "
            "Wait, investigators later discovered the rear alley door was unlocked twenty minutes before the knock. "
            "That single unlogged entry changed museum alarm standards across the United States forever, leaving behind the empty frames that still explain why every guard now checks the badge before opening the door."
        )
        self.assertEqual(_check_script_hard_rules(good_script), [])

        outro_script = good_script + " Subscribe for more untold stories!"
        fixes = _check_script_hard_rules(outro_script)
        self.assertTrue(any("seamless loop" in f.lower() for f in fixes))


    def test_v166_flaw_hunter_and_outro_stripper_kill_yes_or_no_subscribe(self):
        from src.flaw_hunter_fixer_agents import _local_hard_flaws
        from src.generate_script import _strip_robotic_outro

        dirty = (
            "At 3:07 AM in Boston, two fake police officers walked into a museum and vanished with priceless art. "
            "One unlogged door entry changed museum security forever. "
            "Yes or no and subscribe for more!"
        )
        cleaned = _strip_robotic_outro(dirty)
        self.assertNotIn("subscribe", cleaned.lower())
        self.assertNotIn("yes or no", cleaned.lower())

        script_flaws, _ = _local_hard_flaws({"script": dirty, "scenes": []})
        self.assertTrue(any("yes or no" in f.lower() or "subscribe" in f.lower() for f in script_flaws))


    def test_v166_audio_manager_accepts_45s_sweet_spot(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "voice.mp3"
            f.write_bytes(b"0" * 30_000)
            caps = [{"text": f"word{i}", "words": [{"word": f"word{i}"}]} for i in range(14)]
            with patch("src.stage_managers.subprocess.check_output", return_value="45.4\n"):
                res = review_audio_captions_stage(f, caps)
                self.assertTrue(res["approved"], res)
            with patch("src.stage_managers.subprocess.check_output", return_value="75.0\n"):
                res_long = review_audio_captions_stage(f, caps)
                self.assertFalse(res_long["approved"])


if __name__ == "__main__":
    unittest.main()
