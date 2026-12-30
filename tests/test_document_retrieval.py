import tempfile
import json
import unittest
from pathlib import Path

import pymupdf

from rag_fixture import evaluation_pdf
from src.core.agent import RagAgent
from src.core.evidence import validated_quotes
from src.core.embeddings import SentenceEmbedder
from src.core.retrieval import plan_search, referenced_pages
from src.core.schemas import Source
from src.core.store import FaissStore
from src.utills.pdf import extract_chunks


class DocumentRetrievalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.path = Path(folder.name)
        cls.embedder = SentenceEmbedder()
        cls.store = FaissStore(cls.path)
        cls.pdf = evaluation_pdf()
        cls.document = RagAgent(cls.store, cls.embedder, None).ingest("evaluation.pdf", cls.pdf, 500)

    def retrieve(self, question, store=None):
        plan = plan_search(question)
        return (store or self.store).search(self.document.id, self.embedder.encode(plan.queries), plan)

    def test_mixed_native_and_screenshot_ocr(self):
        if any(issue["page"] == 2 and issue["reason"] == "ocr_unavailable_or_failed"
               for issue in self.document.extraction_issues):
            self.skipTest("Install English Tesseract language data to run the OCR regression.")
        sources, _ = self.retrieve("What is the incident recovery code shown in the dashboard?")
        self.assertTrue(any(source.page == 2 and source.kind == "ocr" and "ORCHID-4729" in source.excerpt
                            for source in sources))

    def test_page_queries_are_hard_scoped_including_ranges(self):
        self.assertEqual(referenced_pages("Look at pages 2–4 and 6."), (2, 3, 4, 6))
        sources, coverage = self.retrieve("What is the archive checkpoint on page 3?")
        self.assertEqual(set(source.page for source in sources), {3})
        self.assertTrue(any("TOPAZ" in source.excerpt for source in sources))
        sources, coverage = self.retrieve("What is shown on page 99?")
        self.assertFalse(sources)
        self.assertEqual(coverage["missing_requested_pages"], [99])

    def test_comparison_retrieves_both_sides_and_reports_conflict(self):
        class Conflict:
            def review(self, question, candidates, sources):
                return '{"approved":[0]}'

            def ground(self, question, sources):
                standard = next(source.id for source in sources if source.page == 1 and "30 days" in source.excerpt)
                pilot = next(source.id for source in sources if source.page == 5 and "45 days" in source.excerpt)
                return json.dumps({"claims": [{"kind": "conflict", "text": "The standard is 30 days and the pilot found 45 days.", "evidence": [{"source_id": x.id, "quote": x.excerpt} for x in sources if x.id in {standard, pilot}]}]})

        answer = RagAgent(self.store, self.embedder, Conflict()).ask(
            self.document.id, "Compare the standard and pilot retention periods. Do they disagree?",
        )
        self.assertEqual({source.page for source in answer.sources}, {1, 5})
        self.assertEqual(len(answer.evidence_quotes), 2)
        self.assertIn("Conflict:", answer.answer)
        self.assertEqual(set(answer.conflicting_source_ids), {source.id for source in answer.sources})

    def test_bounded_document_analysis_maintains_section_coverage(self):
        store = FaissStore(self.path, context_tokens=610)
        sources, coverage = self.retrieve("Summarize the entire document.", store)
        self.assertEqual(coverage["scope"], "partial_context")
        self.assertEqual(coverage["sections_indexed"], 8)
        self.assertEqual(coverage["sections_reviewed"], len({source.section for source in sources}))
        self.assertGreater(coverage["sections_reviewed"], 0)
        self.assertEqual(coverage["sections_reviewed"], 8)
        self.assertLessEqual(coverage["context_tokens_estimated"], 610)
        self.assertEqual({source.page for source in sources}, set(coverage["reviewed_pages"]))

    def test_table_rows_keep_headers_and_values(self):
        _, chunks = extract_chunks(self.pdf, 100)
        rows = [chunk.text for chunk in chunks if chunk.kind == "table"]
        self.assertEqual(rows, ["Region: North | Stock: 43", "Region: East | Stock: 91",
                                "Region: South | Stock: 57"])
        sources, _ = self.retrieve("List the regional inventory stock by region.")
        self.assertTrue(set(rows) <= {source.excerpt for source in sources if source.page == 6})

    def test_wrong_page_attribution_is_rejected(self):
        passages = [Source(id=1, page=3, excerpt="TOPAZ"), Source(id=2, page=4, excerpt="JADE")]
        self.assertEqual(validated_quotes('{"quotes":[{"source_id":2,"quote":"TOPAZ"}]}', passages), ([], []))
        self.assertEqual(validated_quotes('{"quotes":[{"source_id":1,"quote":"TOPAZ"}]}', passages)[1], passages[:1])
        self.assertEqual(validated_quotes("The checkpoint is FAKE [1].", passages), ([], []))


    def test_two_columns_keep_reading_order(self):
        with pymupdf.open() as pdf:
            page = pdf.new_page()
            page.insert_text((45, 55), "Reading order", fontsize=20)
            for index, label in enumerate(("first", "second", "third")):
                page.insert_text((48, 110 + index * 30), f"Left {label} paragraph")
                page.insert_text((350, 110 + index * 30), f"Right {label} paragraph")
            _, chunks = extract_chunks(pdf.tobytes(), 500)
        text = "\n".join(chunk.text for chunk in chunks)
        self.assertLess(text.index("Left third"), text.index("Right first"))
