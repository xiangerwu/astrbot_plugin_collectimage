"""Exercise production methods without requiring an AstrBot server locally."""
import ast
import asyncio
import json
import logging
import os
from pathlib import Path
import re
import tempfile
import types
import unittest
from unittest.mock import AsyncMock

from PIL import Image as PILImage


def load_analysis_class():
    source = Path(__file__).resolve().parents[1] / "main.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "CollectImagePlugin")
    names = {
        "_VLM_SUPPORTED_FORMATS",
        "_needs_vlm_format_conversion",
        "_convert_image_for_vlm_sync",
        "_is_non_retryable_llm_error",
        "_llm_generate_with_retry",
        "_analyze_image_content",
        "_build_tags_prompt",
        "_sanitize_tags",
        "_sanitize_generated_text",
    }
    cls.bases = []
    cls.decorator_list = []
    cls.body = [
        n for n in cls.body
        if getattr(n, "name", None) in names
        or (isinstance(n, ast.Assign) and any(getattr(t, "id", None) in names for t in n.targets))
    ]
    namespace = {
        "asyncio": asyncio,
        "json": json,
        "logger": logging.getLogger("test_collectimage"),
        "os": os,
        "re": re,
        "tempfile": tempfile,
        "Optional": object,
        "PILImage": PILImage,
    }
    exec(compile(ast.fix_missing_locations(ast.Module(body=[cls], type_ignores=[])), str(source), "exec"), namespace)
    return namespace["CollectImagePlugin"]


class CombinedAnalysisTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.plugin = load_analysis_class()()
        self.plugin.tags_library = {"hair": [{"name": "long_hair", "cn": "长发"}]}

    async def test_one_call_preserves_metadata_and_sanitizes_tags(self):
        self.plugin._llm_generate_with_retry = AsyncMock(return_value=json.dumps({
            "tags": {"hair": ["长发", "invented"]}, "character": "未知", "description": "长发人物"
        }))
        result = await self.plugin._analyze_image_content("current-provider", "fixture.png")
        self.assertEqual(result, {"tags": {"hair": ["长发"]}, "character": "未知", "description": "长发人物"})
        self.plugin._llm_generate_with_retry.assert_awaited_once()
        self.assertEqual(self.plugin._llm_generate_with_retry.call_args.args[0], "current-provider")
        self.assertEqual(self.plugin._llm_generate_with_retry.call_args.args[2], ["fixture.png"])

    async def test_fenced_json(self):
        self.plugin._llm_generate_with_retry = AsyncMock(return_value='```json\n{"tags": {}, "character": "", "description": "背景"}\n```')
        result = await self.plugin._analyze_image_content("provider", "fixture.png")
        self.assertEqual(result["character"], "未知")

    async def test_invalid_results_do_not_silently_save_empty_metadata(self):
        for response in ["not JSON", "[]", '{"tags": {}, "character": "未知"}', '{"tags": [], "character": "未知", "description": "x"}']:
            with self.subTest(response=response):
                self.plugin._llm_generate_with_retry = AsyncMock(return_value=response)
                with self.assertRaises(ValueError):
                    await self.plugin._analyze_image_content("provider", "fixture.png")
                self.plugin._llm_generate_with_retry.assert_awaited_once()

    async def test_non_vlm_format_converts_to_temp_png_and_cleans_up(self):
        with tempfile.NamedTemporaryFile(suffix=".bmp", delete=False) as tmp:
            bmp_path = tmp.name
        try:
            PILImage.new("RGB", (16, 16), color=(12, 34, 56)).save(bmp_path, format="BMP")
            seen_urls = []

            async def fake_llm_generate(chat_provider_id, prompt, image_urls):
                seen_urls.extend(image_urls)
                self.assertTrue(os.path.isfile(image_urls[0]))
                with PILImage.open(image_urls[0]) as converted:
                    self.assertEqual(converted.format, "PNG")
                return types.SimpleNamespace(completion_text="有效")

            self.plugin.context = types.SimpleNamespace(llm_generate=AsyncMock(side_effect=fake_llm_generate))
            result = await self.plugin._llm_generate_with_retry("provider", "check", [bmp_path])
            self.assertEqual(result, "有效")
            self.assertEqual(len(seen_urls), 1)
            self.assertNotEqual(seen_urls[0], bmp_path)
            self.assertFalse(os.path.exists(seen_urls[0]))
        finally:
            if os.path.exists(bmp_path):
                os.remove(bmp_path)

    async def test_400_unsupported_format_does_not_retry(self):
        self.plugin.context = types.SimpleNamespace(
            llm_generate=AsyncMock(
                side_effect=RuntimeError("Error code: 400 - input_image image_url unsupported image format: unknown")
            )
        )
        with self.assertRaises(RuntimeError):
            await self.plugin._llm_generate_with_retry("provider", "check", ["https://example.com/a.avif"], max_retries=2)
        self.assertEqual(self.plugin.context.llm_generate.await_count, 1)


if __name__ == "__main__":
    unittest.main()
