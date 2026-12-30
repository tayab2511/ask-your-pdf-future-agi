"""Opt-in live benchmark, using a synthetic PDF and the configured Gemini key."""
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

sys.path.insert(0, str(Path.cwd()))

from google.genai.models import Models
from fastapi.testclient import TestClient

from main import create_app
from rag_fixture import CASES, evaluation_pdf
from src.core.config import Settings


def evaluate(key, model, root):
    settings = Settings(index_dir=root, gemini_key=key, gemini_model=model)
    client = TestClient(create_app(settings))
    start = perf_counter()
    upload = client.post("/api/documents", files={"file": ("evaluation.pdf", evaluation_pdf())})
    upload.raise_for_status()
    ingest_ms = round((perf_counter() - start) * 1000)
    doc = upload.json()
    results = []
    generate = Models.generate_content
    for name, question, pages, facts in CASES:
        seen_pages = set()
        seen_excerpts = []
        model_calls = 0
        totals = {"input": 0, "output": 0, "thinking": 0}

        def measure(self, *args, **kwargs):
            nonlocal model_calls
            model_calls += 1
            payload = json.loads(kwargs["contents"])
            seen_pages.update(source["page"] for source in payload["passages"])
            seen_excerpts.extend(source["excerpt"].lower() for source in payload["passages"])
            result = generate(self, *args, **kwargs)
            usage = result.usage_metadata
            if usage:
                totals["input"] += usage.prompt_token_count or 0
                totals["output"] += usage.candidates_token_count or 0
                totals["thinking"] += usage.thoughts_token_count or 0
            return result

        start = perf_counter()
        with patch.object(Models, "generate_content", measure):
            response = client.post(f"/api/documents/{doc['id']}/questions", json={"question": question})
        elapsed = round((perf_counter() - start) * 1000)
        body = response.json()
        cited = {source["page"] for source in body.get("sources", [])}
        answer = body.get("answer", "").lower()
        accurate = all(fact in answer for fact in facts)
        if name == "page":
            accurate = accurate and "jade" not in answer
        results.append({
            "case": name, "status": response.status_code, "required_pages": list(pages),
            "context_pages": sorted(seen_pages), "cited_pages": sorted(cited),
            "evidence_found": sum(any(fact in excerpt for excerpt in seen_excerpts) for fact in facts),
            "evidence_expected": len(facts),
            "accurate": accurate, "grounded_pass": accurate and set(pages) <= cited
            and (name not in {"page", "citation"} or cited == set(pages)),
            "tokens": totals, "calls": model_calls, "ms": elapsed,
            "answer": body.get("answer"), "error": body.get("detail"),
        })
    return {"model": model, "ingest_ms": ingest_ms, "chunks": doc["chunk_count"], "results": results}


if __name__ == "__main__":
    if env_path := os.getenv("RAG_BENCH_ENV"):
        from dotenv import load_dotenv

        load_dotenv(env_path)
    with TemporaryDirectory() as folder:
        config = Settings.from_env()
        result = evaluate(config.gemini_key, config.gemini_model, Path(folder))
        output = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "docs/live-evaluation.json"
        output.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
