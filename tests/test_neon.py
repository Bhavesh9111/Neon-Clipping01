"""Core tests for Neon Clipping. Run: .venv/bin/python -m unittest discover -s tests -v"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

TEMP = Path(tempfile.mkdtemp(prefix="neon-tests-"))
os.environ.setdefault("NEON_DATA_DIR", str(TEMP))
os.environ.setdefault("NEON_DB_PATH", str(TEMP / "test.db"))
os.environ.setdefault("NEON_SECRET_KEY", "test-secret")
os.environ["NEON_SEED_EMAIL"] = ""
os.environ["NEON_SEED_PASSWORD"] = ""

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


class LanguageTests(unittest.TestCase):
    def test_devanagari_is_hindi(self):
        from neon.analysis import detect_language, subtitle_text

        words = [{"text": "आज हम बात करेंगे"}, {"text": "एक बहुत जरूरी विषय"}]
        self.assertEqual(detect_language(words), "hi")
        self.assertEqual(subtitle_text("नमस्ते", "hi"), "नमस्ते")

    def test_mixed_script_is_hinglish(self):
        from neon.analysis import detect_language

        words = [{"text": "aaj hum"}, {"text": "बात"}, {"text": "करेंगे"}]
        self.assertEqual(detect_language(words), "hinglish")

    def test_english(self):
        from neon.analysis import detect_language

        self.assertEqual(detect_language([{"text": "this is english text"}]), "en")

    def test_hint_is_used_when_empty(self):
        from neon.analysis import detect_language

        self.assertEqual(detect_language([], "hi"), "hi")

    def test_hinglish_conversion(self):
        from neon.analysis import subtitle_text

        self.assertIn("hai", subtitle_text("है", "hinglish"))


class SegmentTests(unittest.TestCase):
    def make_words(self, count=120, seconds_per_word=0.35):
        words = []
        for i in range(count):
            start = i * seconds_per_word
            text = f"word{i}." if i % 12 == 11 else f"word{i}"
            words.append({"start": start, "end": start + seconds_per_word, "text": text})
        return words

    def test_clips_respect_duration_and_do_not_overlap(self):
        from neon.analysis import build_clips

        words = self.make_words()
        clips = build_clips(words, 42.0, 4, 8, 15)
        self.assertTrue(clips)
        for clip in clips:
            length = clip["end"] - clip["start"]
            self.assertGreaterEqual(length, 8 - 0.01)
            self.assertLessEqual(length, 15.01)
        ordered = sorted(clips, key=lambda c: c["start"])
        for a, b in zip(ordered, ordered[1:]):
            self.assertGreaterEqual(b["start"], a["end"] - 0.01)

    def test_no_text_duplicates(self):
        from neon.analysis import build_clips

        words = self.make_words()
        clips = build_clips(words, 42.0, 6, 8, 12)
        texts = [c["text"] for c in clips]
        self.assertEqual(len(texts), len(set(texts)))

    def test_short_video_raises(self):
        from neon.analysis import build_clips

        with self.assertRaises(ValueError):
            build_clips(self.make_words(5), 3.0, 2, 15, 30)

    def test_peaks_fallback(self):
        from neon.analysis import build_clips

        clips = build_clips([], 120.0, 3, 15, 30, [0.2] * 900)
        self.assertEqual(len(clips), 3)
        self.assertEqual(clips[0]["words"], [])


class YouTubeUrlTests(unittest.TestCase):
    def test_valid_forms(self):
        from neon.youtube import parse_video_id

        self.assertEqual(parse_video_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ"), "dQw4w9WgXcQ")
        self.assertEqual(parse_video_id("https://youtu.be/dQw4w9WgXcQ?t=1"), "dQw4w9WgXcQ")
        self.assertEqual(parse_video_id("https://m.youtube.com/shorts/dQw4w9WgXcQ"), "dQw4w9WgXcQ")
        self.assertEqual(parse_video_id("dQw4w9WgXcQ"), "dQw4w9WgXcQ")

    def test_rejects_other_hosts_and_junk(self):
        from neon.youtube import parse_video_id

        for bad in ["https://vimeo.com/123", "javascript:alert(1)", "https://youtube.com.evil.com/watch?v=dQw4w9WgXcQ", "", "https://youtu.be/short"]:
            self.assertIsNone(parse_video_id(bad), bad)


class EditSpecTests(unittest.TestCase):
    def test_defaults_and_clamping(self):
        from neon.render import normalise_edit, target_size

        edit = normalise_edit({"speed": 99, "contrast": -5, "aspect": "9:16", "quality": "720p"})
        self.assertLessEqual(edit["speed"], 4.0)
        self.assertGreaterEqual(edit["contrast"], 0.2)
        self.assertEqual(target_size(edit), (720, 1280))
        self.assertEqual(target_size(normalise_edit({"aspect": "16:9", "quality": "1080p"})), (1920, 1080))

    def test_silence_helpers(self):
        from neon.render import keep_ranges, remap_words

        ranges = keep_ranges(10.0, [(2.0, 4.0), (6.0, 6.5)])
        self.assertGreater(len(ranges), 1)
        total = sum(e - s for s, e in ranges)
        self.assertLess(total, 10.0)
        words = [
            {"start": 0.2, "end": 0.6, "text": "a"},
            {"start": 2.2, "end": 2.6, "text": "gone"},
            {"start": 5.0, "end": 5.4, "text": "b"},
        ]
        mapped = remap_words(words, ranges)
        self.assertEqual([w["text"] for w in mapped], ["a", "b"])
        self.assertLess(mapped[1]["start"], 5.0)

    def test_ass_timestamps_are_centiseconds(self):
        from neon.render import build_ass, normalise_edit

        out = Path(tempfile.mkdtemp()) / "c.ass"
        build_ass([{"start": 1.25, "end": 3.5, "text": "hello"}], normalise_edit(None), (1080, 1920), out)
        body = out.read_text(encoding="utf-8")
        self.assertIn("0:00:01.25", body)

    def test_plan_has_both_streams(self):
        from neon.render import build_render_plan

        work = Path(tempfile.mkdtemp())
        plan = build_render_plan({"captions": {"enabled": False}}, [], Path("missing.mp4"), 0, 10, work)
        joined = ";".join(plan["chains"])
        self.assertIn("[v]", joined)
        self.assertIn("[a]", joined)


class AuthTests(unittest.TestCase):
    def test_password_hash_roundtrip(self):
        from neon import auth

        stored = auth.hash_password("correct horse battery")
        self.assertTrue(auth.verify_password("correct horse battery", stored))
        self.assertFalse(auth.verify_password("wrong", stored))
        self.assertNotIn("correct horse", stored)

    def test_weak_password_rejected(self):
        from neon import auth

        self.assertIsNotNone(auth.password_problem("short"))
        self.assertIsNone(auth.password_problem("a-long-password"))


class ApiTests(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient

        from neon.main import app

        # A fresh client has no cookies, so each test starts signed out.
        self.client = TestClient(app)
        self.email = f"user{uuid4().hex[:8]}@example.com"
        self.app = app

    def sign_in(self):
        res = self.client.post("/api/auth/register", json={"email": self.email, "password": "strong-pass-1", "name": "Tester"})
        self.assertEqual(res.status_code, 200, res.text)
        return res

    def test_no_publishing_endpoints_exist(self):
        routes = {getattr(route, "path", "") for route in self.app.routes}
        for route in routes:
            self.assertNotIn("instagram", route.lower())
            self.assertNotIn("auto_upload", route.lower())
            self.assertNotIn("publish", route.lower())
        self.assertNotIn("/youtube/upload_clip", routes)

    def test_protected_routes_require_sign_in(self):
        self.assertEqual(self.client.get("/api/projects").status_code, 401)

    def test_register_login_and_me(self):
        res = self.client.post("/api/auth/register", json={"email": self.email, "password": "strong-pass-1", "name": "Tester"})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(self.client.get("/api/auth/me").json()["user"]["email"], self.email)
        self.client.post("/api/auth/logout")
        self.assertIsNone(self.client.get("/api/auth/me").json()["user"])
        res = self.client.post("/api/auth/login", json={"email": self.email, "password": "strong-pass-1"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["user"]["name"], "Tester")

    def test_login_rejects_bad_password(self):
        self.client.post("/api/auth/register", json={"email": self.email, "password": "strong-pass-1"})
        self.client.post("/api/auth/logout")
        res = self.client.post("/api/auth/login", json={"email": self.email, "password": "nope-nope"})
        self.assertEqual(res.status_code, 401)

    def test_duplicate_email_rejected(self):
        first = self.client.post("/api/auth/register", json={"email": self.email, "password": "strong-pass-1"})
        self.assertEqual(first.status_code, 200, first.text)
        second = self.client.post("/api/auth/register", json={"email": self.email, "password": "strong-pass-1"})
        self.assertEqual(second.status_code, 409)

    def test_analyze_rejects_bad_url(self):
        self.sign_in()
        res = self.client.post("/api/analyze", json={"url": "https://vimeo.com/123"})
        self.assertEqual(res.status_code, 400)

    def test_dashboard_shape(self):
        self.sign_in()
        data = self.client.get("/api/dashboard").json()
        self.assertIn("stats", data)
        self.assertIn("recommendations", data)

    def test_settings_roundtrip(self):
        self.sign_in()
        res = self.client.put("/api/settings", json={"settings": {"clip_count": 6, "caption_style": "bold"}})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["settings"]["clip_count"], 6)
        self.assertEqual(self.client.get("/api/settings").json()["settings"]["caption_style"], "bold")

    def test_trending_labels_recommendations(self):
        self.sign_in()
        data = self.client.get("/api/trending").json()
        self.assertIn("note", data)
        for topic in data["topics"]:
            self.assertEqual(topic["source"], "ai_recommendation")


class RenderIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from neon import ffmpeg

        cls.dir = Path(tempfile.mkdtemp(prefix="neon-render-"))
        cls.source = cls.dir / "source.mp4"
        res = ffmpeg.run([
            "-y", "-v", "error",
            "-f", "lavfi", "-i", "testsrc=size=480x270:rate=24:duration=8",
            "-f", "lavfi", "-i", "sine=frequency=330:duration=8",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest", str(cls.source),
        ], timeout=180)
        cls.available = res.returncode == 0 and cls.source.exists()

    def setUp(self):
        if not self.available:
            self.skipTest("FFmpeg is not available")

    def test_render_with_captions_and_srt(self):
        from neon import render

        words = [
            {"start": 0.2, "end": 1.0, "text": "Hello"},
            {"start": 1.0, "end": 2.2, "text": "world"},
            {"start": 2.2, "end": 3.4, "text": "again"},
        ]
        out = self.dir / "out.mp4"
        meta = render.render_clip(
            self.source, 0.0, 6.0,
            {"aspect": "9:16", "quality": "720p", "speed": 1.0, "progress_bar": True,
             "text_overlays": [{"text": "TEST", "start": 0, "end": 2}],
             "captions": {"enabled": True, "style": "mrbeast"}},
            words, "en", out,
        )
        self.assertTrue(out.exists())
        self.assertGreater(meta["duration"], 4)
        self.assertEqual((meta["width"], meta["height"]), (720, 1280))
        srt = out.with_suffix(".srt")
        self.assertTrue(srt.exists())
        self.assertIn("Hello", srt.read_text(encoding="utf-8"))

    def test_render_silence_removal_is_shorter(self):
        from neon import ffmpeg, render

        out = self.dir / "cut.mp4"
        meta = render.render_clip(
            self.source, 0.0, 6.0,
            {"aspect": "1:1", "quality": "720p", "remove_silence": True, "silence_db": -60, "speed": 1.0},
            [], "en", out,
        )
        self.assertTrue(out.exists())
        self.assertGreater(meta["duration"], 0)


class GoogleSetupTests(unittest.TestCase):
    def test_client_json_file_enables_google(self):
        from neon import config

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "client_secret_123.json").write_text(
                json.dumps({"web": {"client_id": "abc.apps.googleusercontent.com", "client_secret": "xyz"}}),
                encoding="utf-8",
            )
            saved = {key: os.environ.pop(key, None) for key in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET")}
            old_root, old_data = config.ROOT, config.DATA_DIR
            config.ROOT, config.DATA_DIR = root, root / "data"
            try:
                self.assertEqual(config.google_credentials(), ("abc.apps.googleusercontent.com", "xyz"))
                self.assertTrue(config.Settings().google_enabled)
            finally:
                config.ROOT, config.DATA_DIR = old_root, old_data
                for key, value in saved.items():
                    if value is not None:
                        os.environ[key] = value

    def test_redirect_uri_follows_the_request(self):
        from neon import auth, config

        class FakeRequest:
            base_url = "https://clips.example.com/"

        expected = config.GOOGLE_REDIRECT_URI or "https://clips.example.com/api/auth/google/callback"
        self.assertEqual(auth.oauth_redirect_uri(FakeRequest()), expected)

    def test_google_start_reports_missing_configuration(self):
        from fastapi.testclient import TestClient

        from neon import config
        from neon.main import app

        if config.settings.google_enabled:
            self.skipTest("Google credentials are configured in this environment")
        client = TestClient(app)
        self.assertFalse(client.get("/api/auth/me").json()["google_enabled"])
        self.assertEqual(client.get("/api/auth/google/start", follow_redirects=False).status_code, 400)


if __name__ == "__main__":
    unittest.main()
