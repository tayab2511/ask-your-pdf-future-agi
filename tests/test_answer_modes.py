import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from uuid import UUID

import numpy as np

from fastapi.testclient import TestClient

from main import create_app
from src.core.config import Settings
from src.core.retrieval import SearchPlan
from src.core.store import FaissStore
from test_api import TestEmbedder, pdf


class Modes(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name)
        self.requested = []
        self.proposals = []
        self.approvals = []
        self.client = TestClient(create_app(
            Settings(self.path), embedder=TestEmbedder(), llm=self,
        ))
        update = self.client.post("/api/documents", files={"file": ("fixture.pdf", pdf(
            "The venue stock starts at 30. Another shipment adds 45 items.",
            "Lunch is served at noon.",
        ))})
        self.document = update.json()["id"]

    def _send(self, question="What does the venue report say?", **fields):
        return self.client.post(f"/api/documents/{self.document}/questions",
                                json={"question": question, **fields}).json()

    def ground(self, question, sources):
        self.requested.append(("grounded", sources))
        return json.dumps({"claims": self.proposals})

    def answer(self, question, sources):
        self.requested.append(("strict", sources))
        return json.dumps({"quotes": self.proposals})

    def review(self, question, candidates, sources):
        self.requested.append(("review", candidates))
        return json.dumps({"approved": self.approvals})

    def claim(self, kind, text, quote, expression=""):
        return {"kind": kind, "text": text, "expression": expression,
                "evidence": [{"source_id": 1, "quote": quote}]}

    def test_default_paraphrase_retains_only_reviewed_claims(self):
        self.proposals = [
            self.claim("statement", "Initial inventory is 30 units.", "The venue stock starts at 30."),
            self.claim("statement", "The venue is on Mars.", "The venue stock starts at 30."),
        ]
        self.approvals = [0]
        answer = self._send()
        self.assertEqual(answer["mode"], "grounded")
        self.assertIn("Initial inventory is 30 units. [1]", answer["answer"])
        self.assertNotIn("Mars", answer["answer"])
        self.assertEqual([name for name, _ in self.requested], ["grounded", "review"])
        for metric in ("retrieval_ms", "generation_ms", "evidence_validation_ms", "review_ms"):
            self.assertGreaterEqual(answer["performance"][metric], 0)

    def test_math_is_computed_locally_and_labeled(self):
        self.proposals = [self.claim("calculation", "Total venue stock after shipment.",
                                      "The venue stock starts at 30. Another shipment adds 45 items.", "30 + 45")]
        self.approvals = [0]
        answer = self._send("Calculate the venue stock.")
        self.assertIn("Calculation:", answer["answer"])
        self.assertIn("30 + 45 = 75", answer["answer"])

    def test_unsupported_operand_and_fabricated_citation_never_reach_reviewer(self):
        self.proposals = [
            self.claim("calculation", "Total.", "The venue stock starts at 30.", "30 + 999"),
            {"kind": "statement", "text": "No evidence.", "evidence": [{"source_id": 99, "quote": "no"}]},
        ]
        self.approvals = [0, 1]
        self.assertEqual(self._send()["sources"], [])
        self.assertNotIn("review", [name for name, _ in self.requested])

    def test_strict_verbatim_quote_is_reviewed_for_relevance(self):
        self.proposals = [{"source_id": 1, "quote": "The venue stock starts at 30."}]
        blocked = self._send("Why did the venue close?", mode="strict")
        self.assertFalse(blocked["evidence_quotes"])
        self.approvals = [0]
        accepted = self._send("What is the initial venue stock?", mode="strict")
        self.assertEqual(accepted["evidence_quotes"], self.proposals)

    def test_empty_evidence_skips_generation_and_review(self):
        answer = self._send("Which planets on page 99 have oceans?", mode="grounded")
        self.assertFalse(answer["sources"])
        self.assertEqual(self.requested, [])
        for metric in ("generation_ms", "evidence_validation_ms", "review_ms", "model_calls"):
            self.assertEqual(answer["performance"][metric], 0)

    def test_low_cosine_exact_terms_can_rescue_a_passage(self):
        store = FaissStore(self.path)
        sources, _ = store.search(UUID(self.document), np.array([[0, 1]], dtype=np.float32),
                                  SearchPlan(["venue stock"], False, 6))
        self.assertEqual(sources[0].page, 1)
