import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient

from evaluate_premises import CASES, premise_pdf
from main import create_app
from src.core.config import Settings
from src.core.retrieval import plan_search


class FlatEmbedder:
    def encode(self, texts):
        return np.tile(np.array([1.0, 0.0], dtype=np.float32), (len(texts), 1))


class PremiseVerification(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.client = TestClient(create_app(Settings(Path(folder.name), "test-key"), embedder=FlatEmbedder()))
        response = self.client.post("/api/documents", files={"file": ("revisions.pdf", premise_pdf())})
        self.assertEqual(response.status_code, 201)
        self.document = response.json()["id"]

    def ask(self, question, mode):
        response = self.client.post(f"/api/documents/{self.document}/questions",
                                    json={"question": question, "mode": mode})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_subject_query_replaces_assertions_and_preserves_page_scope(self):
        for case, alleged in {"revision": "90", "date": "12", "name": "Morgan", "number": "90"}.items():
            with self.subTest(case=case):
                plan = plan_search(CASES[case][0])
                self.assertEqual(plan.kind, "verification")
                self.assertNotIn(alleged, " ".join(plan.queries))
                self.assertNotIn("evidence", " ".join(plan.queries).lower())
        self.assertIn("revision", plan_search(CASES["revision"][0]).queries[1])
        scoped = plan_search("The backup interval is 90 minutes on page 99, correct?")
        self.assertEqual(scoped.pages, (99,))
        self.assertEqual(scoped.queries, ["The backup interval"])
        self.assertEqual(scoped.kind, "page")
        self.assertEqual(plan_search("Calculate 90 - 45.").kind, "technical")

    def test_confirmations_use_verified_pdf_values_in_both_modes(self):
        for label, (question, page, term) in CASES.items():
            if page is None:
                continue
            for mode in ("strict", "grounded"):
                with self.subTest(label=label, mode=mode), patch("google.genai.Client") as constructor:
                    generate = constructor.return_value.__enter__.return_value.models.generate_content
                    payloads = []

                    def model(**request):
                        payload = json.loads(request["contents"])
                        payloads.append(payload)
                        lookup = payload["question"]
                        self.assertNotEqual(lookup, question)
                        passages = {item["page"]: item for item in payload["passages"]}
                        source = passages[page]
                        quote = {"source_id": source["id"], "quote": source["excerpt"]}
                        if "candidates" in payload:
                            self.assertEqual(lookup, payloads[0]["question"])
                            self.assertEqual(payload["candidates"][0]["evidence"], [quote])
                            if label == "revision":
                                self.assertIn(2, passages)
                                self.assertIn("replacement", lookup)
                            response = {"approved": [0]}
                        elif mode == "strict":
                            response = {"quotes": [quote]}
                        else:
                            response = {"claims": [{"kind": "statement", "text": quote["quote"], "evidence": [quote]}]}
                        return SimpleNamespace(text=json.dumps(response), usage_metadata=None)

                    generate.side_effect = model
                    answer = self.ask(question, mode)
                    self.assertIn(term, answer["answer"])
                    self.assertEqual([item["page"] for item in answer["sources"]], [page])
                    self.assertEqual(answer["performance"]["model_calls"], 2)

    def test_absent_fact_stays_unanswered_and_empty_scope_skips_model(self):
        for mode in ("strict", "grounded"):
            with self.subTest(mode=mode), patch("google.genai.Client") as constructor:
                generate = constructor.return_value.__enter__.return_value.models.generate_content
                payload_key = "quotes" if mode == "strict" else "claims"
                generate.return_value = SimpleNamespace(text=json.dumps({payload_key: []}), usage_metadata=None)
                result = self.ask(CASES["absent"][0], mode)
                self.assertEqual(result["sources"], [])
                self.assertEqual(result["performance"]["model_calls"], 1)
                result = self.ask("The backup interval is 90 minutes on page 99, correct?", mode)
                self.assertEqual(result["sources"], [])
                self.assertEqual(result["performance"]["model_calls"], 0)
                self.assertEqual(generate.call_count, 1)

    def test_fabricated_correction_does_not_reach_reviewer(self):
        with patch("google.genai.Client") as constructor:
            generate = constructor.return_value.__enter__.return_value.models.generate_content
            generate.return_value = SimpleNamespace(
                text='{"quotes":[{"source_id":1,"quote":"The audit deadline is 99 June 2026."}]}',
                usage_metadata=None,
            )
            result = self.ask(CASES["date"][0], "strict")
            self.assertEqual(result["sources"], [])
            self.assertEqual(generate.call_count, 1)
