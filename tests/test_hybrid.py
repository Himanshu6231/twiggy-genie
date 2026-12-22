"""Exercise Groq integration paths without a key, network, or paid requests."""
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx

import catalog
import commerce as shop
import genie
import planner
from server import app, client


class Hybrid(unittest.IsolatedAsyncioTestCase):
    async def test_jain_meal_with_model_supplied_generic_query(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(shop, "DB", tmp + "/test.db"):
            async with app.router.lifespan_context(app):
                for fields in (
                    {"query": "light Jain lunch", "cuisine": "Jain"},
                    {"query": "lunch"},
                    {"cuisine": "North Indian"},
                ):
                    with self.subTest(fields=fields):
                        p = catalog.Profile(city="Mumbai", diet="jain")
                        token = shop.register(p)["token"]
                        uid = shop.auth(token)
                        body = SimpleNamespace(
                            message="get me a light jain lunch", dish_id=None, revision=None
                        )
                        with patch.object(genie, "model_plan", AsyncMock(return_value=fields)):
                            async with client(token) as call:
                                answer = await genie.respond(uid, body, call, lambda _: None)
                        self.assertEqual(answer["kind"], "preview")
                        line = answer["cart"]["items"][0]
                        self.assertTrue(line["jain_friendly"])
                        self.assertLessEqual(line["spice_level"], 2)
                        self.assertFalse(shop.history(uid))

    def test_explicit_request_kept(self):
        fields = {"cuisine": "North Indian", "query": "paneer",
                  "diet": "jain", "exclude_allergens": ["soy"], "max_total": 300}
        self.assertEqual(
            genie.grounded_plan("North Indian paneer for a Jain lunch", fields, {}),
            fields,
        )

    async def test_rate_limit_is_recorded_without_exposing_error_body(self):
        metrics = {}
        def handler(request):
            return httpx.Response(429, headers={"retry-after": "12"},
                                  json={"error": {"message": "sensitive text"}})
        env = {"LLM_KEY": "test-only", "LLM_MODEL": "openai/gpt-oss-120b",
               "LLM_URL": planner.GROQ_CHAT}
        transport = httpx.MockTransport(handler)
        with patch.dict(os.environ, env), patch.object(
            httpx, "AsyncClient", return_value=httpx.AsyncClient(transport=transport)
        ):
            self.assertEqual(await planner.model_plan("lunch", metrics), {})
        self.assertEqual(metrics["planner"], "fallback")
        self.assertEqual(metrics["provider_attempts"], 1)
        self.assertEqual(metrics["retry_after_seconds"], 12)
        self.assertIn("429", metrics["diagnostic"])
        self.assertNotIn("sensitive text", str(metrics))

    def test_cost_estimates(self):
        data = {"usage": {"prompt_tokens": 1000, "completion_tokens": 100}}
        with patch.dict(os.environ, {"INPUT_RATE": "", "OUTPUT_RATE": ""}):
            self.assertAlmostEqual(planner._cost(data, "openai/gpt-oss-120b", True), 0.000401)
            self.assertIsNone(planner._cost(data, "unpriced-model", True))
            self.assertIsNone(planner._cost(data, "openai/gpt-oss-120b", False))
            self.assertIsNone(planner._cost({}, "openai/gpt-oss-20b", True))
