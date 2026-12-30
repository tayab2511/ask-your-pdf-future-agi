import os
import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import numpy as np
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from main import create_app
from src.core.config import Settings
from src.core.embeddings import EmbeddingUnavailable
from src.core.gemini import Gemini
from src.core.retrieval import plan_search, rank_chunks
from src.core.schemas import Source
from src.utills.pdf import split_text


def pdf(*texts):
    writer = PdfWriter()
    for text in texts:
        page = writer.add_blank_page(612, 792)
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({
                NameObject("/F1"): DictionaryObject({
                    NameObject("/Type"): NameObject("/Font"),
                    NameObject("/Subtype"): NameObject("/Type1"),
                    NameObject("/BaseFont"): NameObject("/Helvetica"),
                })
            })
        })
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 36 700 Td ({text}) Tj ET".encode("ascii"))
        page.replace_contents(stream)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


class TestEmbedder:
    def encode(self, texts):
        return np.array([
            [1, 0] if "venue" in text.lower() else [0, 1] for text in texts
        ], dtype=np.float32)


class ApprovingReview:
    def review(self, question, candidates, sources):
        return json.dumps({"approved": [item["index"] for item in candidates]})


class TestLlm(ApprovingReview):
    def answer(self, question, sources):
        if question == "Invalid citation":
            return "Unsupported answer. [999]"
        return json.dumps({"quotes": [{"source_id": sources[0].id, "quote": sources[0].excerpt}]})


class ApiTests(unittest.TestCase):
    def test_gemini_cross_document_payload_uses_json_uuid(self):
        document_id = uuid4()
        with patch("google.genai.Client") as constructor:
            method = constructor.return_value.__enter__.return_value.models.generate_content
            method.return_value = SimpleNamespace(text="The door is blue [1].", usage_metadata=None)
            Gemini("test-key", "test-model").answer("Door color?", [
                Source(id=1, page=2, excerpt="The door is blue.", document_id=document_id),
            ])
        payload = json.loads(method.call_args.kwargs["contents"])
        self.assertEqual(payload["passages"][0]["document_id"], str(document_id))
        config = method.call_args.kwargs["config"]
        self.assertEqual(config.temperature, 0.0)
        self.assertEqual(config.top_p, 0.1)
        self.assertEqual(config.response_mime_type, "application/json")

        source = Source(id=1, page=1, excerpt="The standard retention period is 30 days.")
        with patch("google.genai.Client") as constructor:
            method = constructor.return_value.__enter__.return_value.models.generate_content
            method.return_value = SimpleNamespace(text="{}", usage_metadata=None)
            adapter = Gemini("test-key", "test-model")
            adapter.ground("Why is the standard retention fourteen years?", [source])
            proposal = method.call_args.kwargs
            self.assertEqual(json.loads(proposal["contents"])["premise_check"],
                             "What value does the PDF state for the standard retention?")
            self.assertIn("One source is enough", proposal["config"].system_instruction)
            adapter.answer("Why is the standard retention fourteen years?", [source])
            strict = method.call_args.kwargs
            self.assertEqual(json.loads(strict["contents"])["question"],
                             "What value does the PDF state for the standard retention?")
            evidence = [{"source_id": 1, "quote": source.excerpt}]
            candidate = {"index": 0, "kind": "statement", "text": source.excerpt, "evidence": evidence}
            adapter.review("Why is the standard retention fourteen years?", [candidate], [source])
            correction = json.loads(method.call_args.kwargs["contents"])
            self.assertEqual(correction["question"], "What value does the PDF state for the standard retention?")
            self.assertEqual(correction["candidates"], [candidate])
            adapter.review("Why is the standard retention 30 days?", [candidate], [source])
            self.assertEqual(json.loads(method.call_args.kwargs["contents"])["question"],
                             "Why is the standard retention 30 days?")
            adapter.review("What is retention?", [
                {"index": i, "kind": "statement", "text": f"Claim {i}", "evidence": evidence}
                for i in range(8)
            ], [source])
            review = method.call_args.kwargs
            payload = json.loads(review["contents"])
            self.assertEqual(payload["evidence_pool"], evidence)
            self.assertEqual(payload["passages"][0]["excerpt"], source.excerpt)
            self.assertTrue(all(item["evidence"] == [0] for item in payload["candidates"]))
            self.assertEqual(review["config"].max_output_tokens, 320)
            for request in (proposal, strict, review):
                self.assertEqual(request["config"].temperature, 0.0)
                self.assertEqual(request["config"].top_p, 0.1)

    def test_search_plan_and_overlap(self):
        self.assertEqual(plan_search("Where is the venue?").limit, 6)
        plan = plan_search("Compare PHP forms and SQL queries.")
        self.assertTrue(plan.comparison)
        self.assertTrue(any(query.startswith("PHP forms") for query in plan.queries[1:]))
        text = " ".join(f"word{n:03}" for n in range(80))
        chunks = list(split_text(text, 100))
        self.assertTrue(all(0 < len(chunk) <= 100 for chunk in chunks))
        self.assertEqual(set(" ".join(chunks).split()), set(text.split()))
        self.assertTrue(set(chunks[0].split()) & set(chunks[1].split()))

    def test_document_wide_context_and_citations(self):
        class Summary(ApprovingReview):
            def answer(self, question, sources):
                if len(sources) != 12:
                    return '{"quotes": []}'
                return json.dumps({"quotes": [{"source_id": x.id, "quote": x.excerpt} for x in (sources[0], sources[-1])]})

        client = TestClient(create_app(self.settings, embedder=TestEmbedder(), llm=Summary()))
        upload = client.post("/api/documents", files={"file": (
            "report.pdf", pdf(*(f"Section {i} describes a separate topic." for i in range(1, 13))),
        )})
        self.assertEqual(upload.status_code, 201, upload.text)
        url = f"/api/documents/{upload.json()['id']}/questions"
        for question in ("Summarize the entire document.", "What is the main conclusion?"):
            answer = client.post(url, json={"question": question, "mode": "strict"}).json()
            self.assertEqual([source["page"] for source in answer["sources"]], [1, 12])
            self.assertEqual(answer["coverage"]["scope"], "all_indexed_text")

    def test_textless_page_and_bounded_coverage(self):
        class NoEvidence(ApprovingReview):
            def answer(self, question, sources):
                return '{"quotes": []}'

        client = TestClient(create_app(self.settings, embedder=TestEmbedder(), llm=NoEvidence()))
        upload = client.post("/api/documents", files={"file": (
            "report.pdf", pdf("Opening section.", "", "Closing section."),
        )})
        url = f"/api/documents/{upload.json()['id']}/questions"
        body = {"question": "Summarize the entire document.", "mode": "strict"}
        answer = client.post(url, json=body).json()
        self.assertEqual(answer["coverage"]["pages_indexed"], 2)
        self.assertIn("no extractable text", answer["answer"])
        limited = TestClient(create_app(Settings(self.settings.index_dir, context_tokens=52),
                                        embedder=TestEmbedder(), llm=NoEvidence()))
        answer = limited.post(url, json=body).json()
        self.assertEqual(answer["coverage"]["scope"], "partial_context")
        self.assertIn("Other parts of the PDF", answer["answer"])

    def test_debug_logs_include_queries_scores_and_final_context(self):
        settings = Settings(index_dir=self.settings.index_dir, rag_debug=True)
        client = TestClient(create_app(settings, embedder=TestEmbedder(), llm=TestLlm()))
        with self.assertLogs("uvicorn.error.rag", level="INFO") as captured:
            upload = client.post("/api/documents", files={"file": (
                "event.pdf", pdf("The venue is Seminar Hall."),
            )})
            url = f"/api/documents/{upload.json()['id']}/questions"
            response = client.post(url, json={"question": "Where is the venue?", "mode": "strict"})
        self.assertEqual(response.status_code, 200)
        logs = "\n".join(captured.output)
        for marker in ("RAG extraction", "queries=", "'cosine':", "'page': 1",
                       "RAG final context", "The venue is Seminar Hall."):
            self.assertIn(marker, logs)

    def test_exact_terms_recover_semantically_lower_passage(self):
        passages = ["Review the study notes."] * 8 + [
            "PHP form submission sequence: CONNECT, RECEIVE, INSERT, EXECUTE, CLOSE."
        ]
        ranked = rank_chunks("Explain the PHP form submission steps.", passages, list(range(9)))
        self.assertIn(8, ranked[:6])

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.settings = Settings(index_dir=Path(directory.name))
        self.client = self.make_client()

    def make_client(self):
        return TestClient(create_app(self.settings, embedder=TestEmbedder(), llm=TestLlm()))

    def upload(self, contents, **fields):
        return self.client.post(
            "/api/documents", files={"file": ("event.pdf", contents, "application/pdf")}, data=fields,
        )

    def test_upload_and_answer_after_restart(self):
        files = pdf("Lunch is served at noon.", "The venue is Seminar Hall.")
        upload = self.upload(files)
        self.assertEqual(upload.status_code, 201, upload.text)
        document = upload.json()
        self.assertEqual(document["chunk_size"], 500)
        self.assertEqual(document["chunk_count"], 2)
        self.assertTrue((self.settings.index_dir / document["id"] / "index.faiss").is_file())
        self.assertEqual(self.upload(pdf("The venue is outdoors.")).status_code, 201)
        client = self.make_client()
        url = f"/api/documents/{document['id']}"
        self.assertEqual(client.get(url).json(), document)
        answer = client.post(f"{url}/questions", json={"question": "What is the venue?", "mode": "strict"})
        self.assertEqual(answer.status_code, 200, answer.text)
        self.assertEqual(answer.json()["sources"], [
            {"id": 1, "page": 2, "excerpt": "The venue is Seminar Hall.", "section": "Page 2", "kind": "text"}
        ])
        uncited = client.post(f"{url}/questions", json={"question": "Invalid citation", "mode": "strict"})
        self.assertEqual(uncited.json()["sources"], [])

    def test_low_similarity_never_reaches_gemini_even_in_broad_or_page_routes(self):
        class NeverGenerate:
            def answer(self, question, sources):
                raise AssertionError("Generation must not run without eligible evidence")

        client = TestClient(create_app(self.settings, embedder=TestEmbedder(), llm=NeverGenerate()))
        upload = client.post("/api/documents", files={"file": ("report.pdf", pdf("The venue is Hall A."))})
        url = f"/api/documents/{upload.json()['id']}/questions"
        for question in ("What is the capital of Iceland?", "Summarize volcanic hazards", "What does page 1 say about volcanoes?"):
            with self.subTest(question=question):
                answer = client.post(url, json={"question": question, "mode": "strict"})
                self.assertEqual(answer.status_code, 200, answer.text)
                self.assertEqual(answer.json()["performance"]["model_calls"], 0)
                self.assertEqual(answer.json()["evidence_quotes"], [])

    def test_valid_id_with_fabricated_quote_is_rejected(self):
        class Fabricates:
            def answer(self, question, sources):
                return '{"quotes":[{"source_id":1,"quote":"The venue is Mars."}]}'

        upload = self.upload(pdf("The venue is Hall A.")).json()
        client = TestClient(create_app(self.settings, embedder=TestEmbedder(), llm=Fabricates()))
        answer = client.post(f"/api/documents/{upload['id']}/questions", json={"question": "What is the venue?", "mode": "strict"}).json()
        self.assertEqual(answer["sources"], [])
        self.assertEqual(answer["performance"]["outcome"], "insufficient_evidence")
        self.assertNotIn("Mars", answer["answer"])

    def test_custom_chunk_size_and_error_responses(self):
        contents = pdf("This is some text repeated several times. " * 12)
        upload = self.upload(contents, chunk_size=100)
        self.assertEqual(upload.status_code, 201, upload.text)
        self.assertGreater(upload.json()["chunk_count"], 1)
        self.assertEqual(self.upload(contents, chunk_size=0).status_code, 422)
        self.assertEqual(self.upload(b"not a PDF").status_code, 422)
        self.assertEqual(self.client.get(f"/api/documents/{uuid4()}").status_code, 404)

    def test_web_pages_and_missing_key(self):
        self.assertIn("Upload a PDF", self.client.get("/").text)
        self.assertIn("Ask a question", self.client.get("/ask").text)
        self.assertEqual(self.client.get("/static/ask.js").status_code, 200)
        document = self.upload(pdf("The venue is Seminar Hall.")).json()
        client = TestClient(create_app(self.settings, embedder=TestEmbedder()))
        response = client.post(f"/api/documents/{document['id']}/questions", json={"question": "Venue?", "mode": "strict"})
        self.assertEqual(response.status_code, 503)

    def test_local_request_boundary_and_early_upload_limit(self):
        self.assertEqual(self.client.get("/api/documents", headers={"Host": "untrusted.example"}).status_code, 400)
        self.assertEqual(self.client.post("/api/documents", headers={"Origin": "https://untrusted.example"}).status_code, 403)
        self.assertEqual(self.client.post("/api/documents", headers={"Content-Length": "30000000"}).status_code, 413)

    def test_model_error_message(self):
        class UnavailableEmbedder:
            def encode(self, texts):
                raise EmbeddingUnavailable("Install the embedding dependencies.")

        self.client = TestClient(create_app(self.settings, embedder=UnavailableEmbedder()))
        response = self.upload(pdf("The venue is Seminar Hall."))
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["detail"], "Install the embedding dependencies.")

    @unittest.skipUnless(os.getenv("TEST_REAL_EMBEDDINGS") == "1", "Opt-in MiniLM download")
    def test_real_model_retrieval(self):
        client = TestClient(create_app(self.settings, llm=TestLlm()))
        contents = pdf("Lunch is served at noon.", "The venue is Seminar Hall.")
        upload = client.post("/api/documents", files={"file": ("event.pdf", contents)})
        self.assertEqual(upload.status_code, 201, upload.text)
        document_id = upload.json()["id"]
        answer = client.post(
            f"/api/documents/{document_id}/questions", json={"question": "Where is the event venue?", "mode": "strict"},
        )
        self.assertEqual(answer.status_code, 200, answer.text)
        self.assertEqual(answer.json()["sources"][0]["page"], 2)
