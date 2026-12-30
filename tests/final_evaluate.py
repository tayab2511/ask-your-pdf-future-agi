"""Run the local, deterministic evidence evaluation. No Gemini requests are made."""
import json
import statistics
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

sys.path.insert(0, str(Path.cwd()))

import pymupdf
from fastapi.testclient import TestClient

from main import create_app
from rag_fixture import evaluation_pdf
from src.core.agent import RagAgent
from src.core.evidence import validated_quotes
from src.core.calculation import verify_calculation
from src.core.config import Settings
from src.core.embeddings import SentenceEmbedder
from src.core.metrics import active_trace
from src.core.retrieval import plan_search
from src.core.schemas import Source
from src.core.store import FaissStore


# Pages are physical PDF pages. Relevance is defined at the labeled page, not every chunk on it.
CASES = [
    ("factual", "What is the project codename?", {1: "NORTHSTAR"}),
    ("factual", "How long is standard retention?", {1: "30 days"}),
    ("semantic", "What is the initiative's internal name?", {1: "NORTHSTAR"}),
    ("semantic", "Where are records physically secured?", {3: "sealed vault"}),
    ("semantic", "How often should copies be backed up?", {8: "weekly backups"}),
    ("screenshot", "What is the incident recovery code shown in the dashboard?", {2: "ORCHID-4729"}),
    ("screenshot", "Read the recovery identifier from the screenshot on page 2.", {2: "ORCHID-4729"}),
    ("page", "What is the archive checkpoint on page 3?", {3: "TOPAZ"}),
    ("page", "What is the archive checkpoint on page 4?", {4: "JADE"}),
    ("page", "Which security finding is on page 7?", {7: "credential rotation"}),
    ("page", "What is the recommendation on page 8?", {8: "weekly backups"}),
    ("page_range", "List the checkpoints on pages 3–4.", {3: "TOPAZ", 4: "JADE"}),
    ("page_list", "What are the findings on pages 5 and 7?", {5: "45 days", 7: "credential rotation"}),
    ("section", 'What is the checkpoint in section "Archive Revision"?', {4: "JADE"}),
    ("section", 'What policy is described in section "Project Overview"?', {1: "30 days"}),
    ("comparison", "Compare the standard and pilot retention periods.", {1: "30 days", 5: "45 days"}),
    ("conflict", "Do the standard and pilot agree about retention?", {1: "30 days", 5: "45 days"}),
    ("conflict", "Which different checkpoints are mentioned in the archive policy and revision?", {3: "TOPAZ", 4: "JADE"}),
    ("table", "What is the stock for North?", {6: "North | Stock: 43"}),
    ("table", "How many stock units are listed for East?", {6: "East | Stock: 91"}),
    ("table", "What value does the inventory table give South?", {6: "South | Stock: 57"}),
    ("table", "List North, East, and South stock from the table.", {6: "South | Stock: 57"}),
    ("multi_chunk", "Explain the security findings and final backup recommendations.", {7: "credential rotation", 8: "weekly backups"}),
    ("multi_chunk", "Combine the project codename and its incident recovery code.", {1: "NORTHSTAR", 2: "ORCHID-4729"}),
    ("document", "Summarize the entire PDF including the security and final recommendations.", {7: "credential rotation", 8: "weekly backups"}),
    ("document", "Provide an overview of all sections including inventory and archive revision.", {4: "JADE", 6: "Stock: 91"}),
    ("math_evidence", "Calculate the difference between pilot retention and standard retention.", {1: "30 days", 5: "45 days"}),
    ("math_evidence", "Calculate the total stock listed for North and East.", {6: "East | Stock: 91"}),
]


def checked(results, label, ok, **details):
    results.append({"case": label, "passed": bool(ok), **details})


def run(root):
    results = []
    embedder = SentenceEmbedder()
    store = FaissStore(root)
    agent = RagAgent(store, embedder, None)
    fixture = evaluation_pdf()
    start = perf_counter()
    document = agent.ingest("Evaluation.pdf", fixture, 500)
    ingest_ms = round((perf_counter() - start) * 1000)
    for category, question, evidence in CASES:
        plan = plan_search(question)
        started = perf_counter()
        trace = {}
        marker = active_trace.set(trace)
        try:
            vectors = embedder.encode_queries(plan.queries)
            hits, coverage = store.search(document.id, vectors, plan)
        finally:
            active_trace.reset(marker)
        pages = {source.page for source in hits}
        relevant = set(evidence)
        found = sum(any(source.page == page and value.casefold() in source.excerpt.casefold()
                        for source in hits) for page, value in evidence.items())
        scoped = not plan.pages or pages <= set(plan.pages)
        checked(results, question, found == len(evidence) and scoped, category=category,
                expected_pages=sorted(relevant), retrieved_pages=sorted(pages),
                evidence_found=found, evidence_expected=len(evidence),
                page_precision=round(len(pages & relevant) / max(1, len(pages)), 3),
                page_recall=round(len(pages & relevant) / len(relevant), 3),
                selected_chunks=len(hits), estimated_context_tokens=coverage["context_tokens_estimated"],
                elapsed_ms=round((perf_counter() - started) * 1000, 2), **trace)

    calc_sources = ["Standard period: 30 days.", "Pilot period: 45 days.", "Stock is 43 and 91."]
    for expression, expected in [("45 - 30", "15"), ("43 + 91", "134")]:
        checked(results, expression, verify_calculation(expression, calc_sources) == expected, category="verified_math")
    for expression in ("30 + 999", "30 ** 45", "30 / (45 - 45)"):
        try:
            verify_calculation(expression, calc_sources)
        except ValueError:
            rejected = True
        else:
            rejected = False
        checked(results, expression, rejected, category="math_rejection")

    class LocalModel:
        def review(self, question, candidates, sources):
            return json.dumps({"approved": [item["index"] for item in candidates]})

        def answer(self, question, sources):
            if question.startswith(("What is the capital", "Why is standard")):
                return '{"quotes": []}'
            selections = [next((source for source in sources if source.document_name == name), None)
                          for name in ("Evaluation.pdf", "Extra.pdf")]
            if any(source is None for source in selections):
                return '{"quotes": []}'
            return json.dumps({"quotes": [{"source_id": source.id, "quote": source.excerpt}
                                         for source in selections]})

    app = create_app(Settings(root), embedder=embedder, llm=LocalModel())
    client = TestClient(app)
    base = f"/api/documents/{document.id}"
    duplicate = client.post("/api/documents", files={"file": ("duplicate.pdf", fixture)})
    checked(results, "Identical upload reuses index", duplicate.json().get("id") == str(document.id),
            category="persistence")
    for question, label in [("What is the capital of Iceland?", "Unanswerable policy"),
                            ("Why is standard retention 14 years?", "False premise policy")]:
        response = client.post(base + "/questions", json={"question": question, "mode": "strict"}).json()
        checked(results, label, response.get("performance", {}).get("outcome") == "insufficient_evidence",
                category="abstention_with_stub")
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((48, 60), "The contingency plan requires weekly backups.")
        extra = agent.ingest("Extra.pdf", pdf.tobytes(), 500)
    response = client.post(base + "/questions", json={
        "question": "Compare the documents", "mode": "strict", "additional_document_ids": [str(extra.id)],
    }).json()
    checked(results, "Explicit multi-document citations", len({item.get("document_id") for item in
                                                               response.get("sources", [])}) == 2,
            category="multiple_documents")
    sources = [Source(id=1, page=3, excerpt="TOPAZ")]
    checked(results, "Reject page 4 attribution to page 3 source",
            not validated_quotes('{"quotes":[{"source_id":99,"quote":"TOPAZ"}]}', sources)[1], category="citation")
    checked(results, "Reject cross-origin library deletion",
            client.delete(f"/api/documents/{extra.id}", headers={"Origin": "https://example.org"}).status_code == 403,
            category="security")
    checked(results, "Remove index without losing original bytes on disk",
            client.delete(f"/api/documents/{extra.id}").status_code == 204
            and client.get(f"/api/documents/{extra.id}").status_code == 404
            and any((root / ".trash").iterdir()), category="persistence")
    with pymupdf.open() as pdf:
        for page in range(1, 140):
            pdf.new_page().insert_text((48, 60), f"Archive sheet {page:03}. Validation marker {page:03}-LANTERN.")
        started = perf_counter()
        large = agent.ingest("139-page-synthetic.pdf", pdf.tobytes(), 500)
    large_ms = round((perf_counter() - started) * 1000)
    q = "What is the validation marker on page 139?"
    plan = plan_search(q)
    hits, _ = store.search(large.id, embedder.encode_queries(plan.queries), plan)
    checked(results, "139-page upload and late-page retrieval",
            large.page_count == 139 and any(hit.page == 139 and "139-LANTERN" in hit.excerpt for hit in hits),
            category="large_document", ingest_ms=large_ms)

    evidence_cases = results[:len(CASES)]
    return {"fixture": {"pages": document.page_count, "chunks": document.chunk_count, "ingest_ms": ingest_ms},
            "passed": sum(case["passed"] for case in results), "total": len(results),
            "mean_page_precision": statistics.mean(case["page_precision"] for case in evidence_cases),
            "mean_page_recall": statistics.mean(case["page_recall"] for case in evidence_cases),
            "evidence_found": sum(case["evidence_found"] for case in evidence_cases),
            "evidence_expected": sum(case["evidence_expected"] for case in evidence_cases),
            "median_local_retrieval_plus_embedding_ms": statistics.median(case["elapsed_ms"] for case in evidence_cases),
            "cases": results}


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        report = run(Path(directory))
    output = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "docs/local-evaluation.json"
    output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Local evaluation: {report['passed']}/{report['total']} checks passed.")
