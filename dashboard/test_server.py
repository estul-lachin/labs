"""Unit tests for the local workbench server."""
import os
import unittest
from unittest import mock

from fastapi import HTTPException
from fastapi.testclient import TestClient

from dashboard import server


class AIConfigTests(unittest.TestCase):
    def test_ai_url_normalization(self):
        cases = {
            "": "http://127.0.0.1:1234/v1/chat/completions",
            "http://127.0.0.1:1234": "http://127.0.0.1:1234/v1/chat/completions",
            "http://127.0.0.1:1234/": "http://127.0.0.1:1234/v1/chat/completions",
            "http://127.0.0.1:1234/v1": "http://127.0.0.1:1234/v1/chat/completions",
            "http://127.0.0.1:1234/v1/": "http://127.0.0.1:1234/v1/chat/completions",
            "http://127.0.0.1:1234/v1/chat/completions": "http://127.0.0.1:1234/v1/chat/completions",
        }
        for raw, expected in cases.items():
            env = {"UIG_LAB_AI_URL": raw} if raw else {}
            with mock.patch.dict(os.environ, env, clear=False):
                if not raw:
                    os.environ.pop("UIG_LAB_AI_URL", None)
                self.assertEqual(server._ai_url(), expected)

    def test_ai_model(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("UIG_LAB_AI_MODEL", None)
            self.assertEqual(server._ai_model(), "qwen4-35b-a3b")
        with mock.patch.dict(os.environ, {"UIG_LAB_AI_MODEL": "custom-model"}, clear=False):
            self.assertEqual(server._ai_model(), "custom-model")
        with mock.patch.dict(os.environ, {"UIG_LAB_AI_MODEL": "   "}, clear=False):
            self.assertEqual(server._ai_model(), "qwen4-35b-a3b")

    def test_ai_ttl(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("UIG_LAB_AI_TTL", None)
            self.assertEqual(server._ai_ttl(), 60)
        with mock.patch.dict(os.environ, {"UIG_LAB_AI_TTL": "0"}, clear=False):
            self.assertIsNone(server._ai_ttl())
        with mock.patch.dict(os.environ, {"UIG_LAB_AI_TTL": "-5"}, clear=False):
            self.assertIsNone(server._ai_ttl())
        with mock.patch.dict(os.environ, {"UIG_LAB_AI_TTL": "300"}, clear=False):
            self.assertEqual(server._ai_ttl(), 300)
        with mock.patch.dict(os.environ, {"UIG_LAB_AI_TTL": "not-a-number"}, clear=False):
            self.assertEqual(server._ai_ttl(), 60)


class HelperTests(unittest.TestCase):
    def test_image_extension(self):
        self.assertEqual(server.image_extension(b"\x89PNG\r\n\x1a\nrest"), "png")
        self.assertEqual(server.image_extension(b"\xff\xd8\xffrest"), "jpg")
        self.assertEqual(server.image_extension(b"GIF89arest"), "gif")
        self.assertEqual(server.image_extension(b"RIFF1234WEBPrest"), "webp")
        self.assertIsNone(server.image_extension(b"not an image"))

    def test_notes_section_ignores_heading_inside_code_fence(self):
        lines = [
            "# Lab",
            "## My notes",
            "```bash",
            "## comment inside fence",
            "echo hi",
            "```",
            "more notes",
            "## Next section",
        ]
        self.assertEqual(server.notes_section(lines), (1, 7))

    def test_notes_section_missing_raises_409(self):
        with self.assertRaises(HTTPException) as ctx:
            server.notes_section(["# Lab", "## Tasks"])
        self.assertEqual(ctx.exception.status_code, 409)

    def test_code_block_escapes_backticks(self):
        block = server.code_block("echo ```test```")
        self.assertTrue(block.startswith("````text\n"))
        self.assertTrue(block.endswith("\n````"))


class HttpSecurityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(server.app, base_url="http://127.0.0.1:18700")
        cls.sample_lab = next(iter(server.catalogue))

    def test_post_requires_local_origin(self):
        resp = self.client.post(f"/labs/{self.sample_lab}/notes", json={"text": "hi"})
        self.assertEqual(resp.status_code, 403)
        resp = self.client.post(
            f"/labs/{self.sample_lab}/notes",
            json={"text": "hi"},
            headers={"Origin": "http://evil.example"},
        )
        self.assertEqual(resp.status_code, 403)

    def test_host_header_restriction(self):
        bad_client = TestClient(server.app, base_url="http://evil.example")
        resp = bad_client.get("/")
        self.assertEqual(resp.status_code, 400)

    def test_screenshot_rejects_bad_filename_and_extension(self):
        resp = self.client.get(f"/labs/{self.sample_lab}/screenshots/README.md")
        self.assertEqual(resp.status_code, 404)
        resp = self.client.get(f"/labs/{self.sample_lab}/screenshots/..%2FREADME.md")
        self.assertEqual(resp.status_code, 404)

    def test_screenshot_upload_rejects_invalid_content_length(self):
        resp = self.client.post(
            f"/labs/{self.sample_lab}/screenshot?alt=Test+shot&slug=test-shot",
            content=b"not-checked-yet",
            headers={
                "Origin": server.ORIGIN,
                "Content-Length": "invalid",
            },
        )
        self.assertEqual(resp.status_code, 400)


if __name__ == "__main__":
    unittest.main()
