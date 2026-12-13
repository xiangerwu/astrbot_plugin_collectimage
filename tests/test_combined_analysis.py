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
from unittest.mock import AsyncMock, Mock
from typing import Optional

from PIL import Image as PILImage


def load_analysis_class():
    source = Path(__file__).resolve().parents[1] / "main.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "CollectImagePlugin")
    names = {
        "on_group_message", "_process_image_task", "_do_process_single_image",
        "_do_process_forward_image", "analyze_image", "identify_characters",
        "_jev_filter_enabled", "_jev_decide_valid_art",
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
    for method in cls.body:
        if getattr(method, "name", None) == "on_group_message":
            method.decorator_list = []
    namespace = {
        "asyncio": asyncio,
        "json": json,
        "logger": logging.getLogger("test_collectimage"),
        "os": os,
        "re": re,
        "tempfile": tempfile,
        "Optional": Optional,
        "AstrMessageEvent": object,
        "PILImage": PILImage,
    }
    exec(compile(ast.fix_missing_locations(ast.Module(body=[cls], type_ignores=[])), str(source), "exec"), namespace)
    return namespace["CollectImagePlugin"]


class CombinedAnalysisTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.plugin = load_analysis_class()()
        self.plugin.config = {"allowed_groups": ["1"], "jev_filter_api_key": "test"}
        self.plugin.tags_library = {"hair": [{"name": "long_hair", "cn": "长发"}]}

    async def test_disabled_collection_skips_messages_and_queued_images(self):
        plugin = self.plugin
        plugin.config["enable_llm_filter"] = False
        event = Mock()
        event.get_group_id.return_value = "1"
        await plugin.on_group_message(event)
        event.get_messages.assert_not_called()
        plugin._queued_image_ids = {"single", "forward"}
        plugin._check_image_size = Mock()
        plugin._download_image_safely = AsyncMock()
        for kind in ("single", "forward"):
            await plugin._process_image_task(dict(
                type=kind, image_id=kind, event=event, group_id="1",
                sender_id="2", local_path="fixture.png", image_url="fixture.png",
            ))
        self.assertFalse(plugin._queued_image_ids)
        plugin._check_image_size.assert_not_called()
        plugin._download_image_safely.assert_not_awaited()

    async def test_disabled_content_skips_all_automatic_model_calls(self):
        plugin = self.plugin
        plugin.config.update(enable_llm_content=False, jev_filter_enabled=True)
        plugin._get_provider_id = AsyncMock()
        plugin.recognize_character_from_file = AsyncMock()
        plugin._jev_decide_valid_art = AsyncMock()
        event = object()
        result = await plugin.analyze_image("fixture.png", event)
        self.assertEqual((result["filter_result"], result["tags"], result["description"]), ("有效", {}, ""))
        ident = await plugin.identify_characters("fixture.png", result["character"], event)
        self.assertEqual(ident["character"], "[]")
        plugin._get_provider_id.assert_not_awaited()
        plugin.recognize_character_from_file.assert_not_awaited()
        plugin._jev_decide_valid_art.assert_not_awaited()

    async def test_jev_requires_switch_and_nonblank_key_and_falls_back(self):
        plugin = self.plugin
        plugin._get_provider_id = AsyncMock(return_value="provider")
        plugin._llm_generate_with_retry = AsyncMock(return_value="無效")
        for enabled, key in [(False, "test"), (True, " "), (True, "")]:
            plugin.config.update(jev_filter_enabled=enabled, jev_filter_api_key=key)
            self.assertIsNone(await plugin._jev_decide_valid_art("summary"))
        plugin._jev_decide_valid_art = AsyncMock(return_value=None)
        plugin.config.update(jev_filter_enabled=False, jev_filter_api_key="test")
        result = await plugin.analyze_image("fixture.png", object())
        self.assertEqual(result["filter_result"], "无效")
        plugin._jev_decide_valid_art.assert_not_awaited()
        plugin._llm_generate_with_retry.assert_awaited_once()
        plugin.config["jev_filter_enabled"] = True
        plugin._llm_generate_with_retry.side_effect = ["summary", "无效"]
        result = await plugin.analyze_image("fixture.png", object())
        plugin._jev_decide_valid_art.assert_awaited_once_with("summary")
        self.assertEqual(result["filter_result"], "无效")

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
