"""Offline contract checks, including fail-closed routing."""

import importlib.util
import json
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "gateway", Path(__file__).resolve().parents[1] / "app/services/itworx_gateway.py"
)
gateway = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gateway)


class GatewayTests(unittest.TestCase):
    def test_public_projection(self):
        metric = SimpleNamespace(theme="population", is_estimate=True, value=4711, source="private")
        question = "Welke metingen zijn schattingen?"
        with patch.object(gateway, "enabled", return_value=True), patch.object(gateway, "request") as send:
            send.return_value = {"choices": [{"message": {"content": '{"answer":"De bevolking is een schatting."}'}}]}
            for text, history in [(question + " extra", []), (question, ["secret"])]:
                self.assertIsNone(gateway.public_overview(text, history, [metric], 2))
            send.assert_not_called()
            self.assertTrue(gateway.public_overview(question, [], [metric], 2))
            payload = send.call_args.args[0]
            self.assertEqual(payload["model"], "public.text@1")
            self.assertEqual(json.loads(payload["messages"][1]["content"]),
                             {"task":"estimates", "themes":[{"theme":"population", "estimate":True}]})
            send.return_value = {"choices":[{"message":{"content":'{"answer":"999"}'}}]}
            self.assertIsNone(gateway.public_overview(question, [], [metric], 2))

    def test_default_private(self):
        with patch.object(gateway, "request") as send:
            send.return_value = {"choices": [{"message": {"content": "ok"}}]}
            self.assertEqual(gateway.complete("rule", "private"), "ok")
            self.assertEqual(send.call_args.args[0]["model"], "local.text@1")

    def test_reject_truncation(self):
        with patch.object(gateway, "request") as send:
            send.return_value = {
                "choices": [
                    {"message": {"content": "partial"}, "finish_reason": "length"}
                ]
            }
            with self.assertRaises(ValueError):
                gateway.complete("rule", "public", public=True)
            self.assertEqual(send.call_count, 1)
            self.assertEqual(send.call_args.args[0]["model"], "public.text@1")

    def test_no_insecure_transport(self):
        with patch.dict(
            os.environ,
            {"ITWORX_AI_URL": "http://untrusted.invalid", "ITWORX_AI_TOKEN": "fake"},
        ), self.assertRaises(ValueError):
            gateway.request(None, 1)


if __name__ == "__main__":
    unittest.main()
