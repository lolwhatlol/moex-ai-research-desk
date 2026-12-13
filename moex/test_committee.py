import unittest
import io
import json
from unittest.mock import patch

from moex import llm
from moex.committee import review


class CommitteeTests(unittest.TestCase):
    def setUp(self):
        self.report = {
            "schema_version": 1, "snapshot_sha256": "test", "instrument": {"secid": "SBER"},
            "coverage": {"status": "matched"}, "metrics": {}, "backtest": None,
            "backtest_status": "insufficient_data", "limitations": [],
        }

    def test_same_evidence_and_unknown_reference(self):
        received = []

        def fake_provider(model, instruction, evidence, schema):
            received.append(evidence)
            ref = "unknown" if "контраргументы" in instruction else "instrument.secid"
            return {"findings": [{"text": "Test finding", "evidence_refs": [ref]}]}, "resolved-model"

        result = review(self.report, "configured-model", provider=fake_provider)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["roles"]["challenger"]["status"], "failed")
        self.assertEqual(result["roles"]["strategist"]["model"], "resolved-model")
        self.assertEqual(len(received), 3)
        self.assertTrue(all(packet is received[0] for packet in received))

    def test_missing_key_leaves_all_roles_failed_without_transport(self):
        with patch.dict("os.environ", {}, clear=True), patch.object(llm, "urlopen") as transport:
            result = review(self.report, "configured-model")
        self.assertEqual(result["status"], "failed")
        transport.assert_not_called()

    def test_responses_transport_uses_structured_output(self):
        response = {
            "status": "completed", "model": "actual-model",
            "output": [{"type": "message", "content": [{"type": "output_text", "text": '{"findings":[]}'}]}],
        }
        with patch.dict("os.environ", {"OPENAI_API_KEY": "test-key"}, clear=True), patch.object(
            llm, "urlopen", return_value=io.BytesIO(json.dumps(response).encode())
        ) as transport:
            answer, model = llm.ask("configured-model", "review", {"ticker": "SBER"}, {"type": "object"})
        request = transport.call_args.args[0]
        body = json.loads(request.data)
        self.assertEqual(request.full_url, "https://api.openai.com/v1/responses")
        self.assertEqual(body["text"]["format"]["type"], "json_schema")
        self.assertFalse(body["store"])
        self.assertEqual(answer, {"findings": []})
        self.assertEqual(model, "actual-model")
