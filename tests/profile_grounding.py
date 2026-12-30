"""Opt-in matched live profiling. Uses invented PDFs and writes no credentials."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

sys.path.insert(0, str(Path.cwd()))

from dotenv import load_dotenv
from fastapi.testclient import TestClient

from main import create_app
from rag_fixture import evaluation_pdf
from src.core import agent
from src.core.config import Settings
from src.core.gemini import Gemini


QUESTIONS = [
    ("false-premise", "Why is the standard retention fourteen years?", {1}, ("30 days", "thirty days")),
    ("exact", "What is the archive checkpoint on page 3?", {3}, ("topaz",)),
    ("comparison", "Compare the standard and pilot retention periods.", {1, 5}, ()),
    ("no-evidence", "What is the capital of Iceland on page 99?", set(), ()),
]
EXTRA = [
    ("grounded", "summary", "Summarize the entire document, including security and final recommendations.", {7, 8},
     ("weekly backups",)),
    ("grounded", "math", "Calculate how many more days the pilot measured than the standard.", {1, 5}, ("= 15",)),
]


def measure(settings, with_extras, selected):
    with TemporaryDirectory() as directory:
        timings = {}
        diagnostics = {}

        def timed(name, call, *args):
            start = perf_counter()
            try:
                return call(*args)
            finally:
                timings[name] = timings.get(name, 0) + round((perf_counter() - start) * 1000, 2)

        class ProfiledGemini(Gemini):
            def ground(self, question, sources):
                diagnostics["proposal_pages"] = [source.page for source in sources]
                result = timed("proposal_ms", super().ground, question, sources)
                if question == QUESTIONS[0][1] or question == EXTRA[-1][2]:
                    diagnostics["proposal"] = result
                if question == QUESTIONS[0][1]:
                    diagnostics["sent_standard_text"] = any("standard retention period is 30 days" in s.excerpt.lower()
                                                            for s in sources)
                return result

            def answer(self, question, sources):
                diagnostics["proposal_pages"] = [source.page for source in sources]
                result = timed("proposal_ms", super().answer, question, sources)
                if question == QUESTIONS[0][1]:
                    diagnostics["proposal"] = result
                return result

            def review(self, question, candidates, sources):
                result = timed("review_ms", super().review, question, candidates, sources)
                if question == QUESTIONS[0][1]:
                    diagnostics["review"] = result
                return result

        client = TestClient(create_app(Settings(Path(directory)), llm=ProfiledGemini(
            settings.gemini_key, settings.gemini_model)))
        upload = client.post("/api/documents", files={"file": ("evaluation.pdf", evaluation_pdf())})
        upload.raise_for_status()
        document = upload.json()["id"]
        cases = [(mode, *case) for mode in ("grounded", "strict") for case in QUESTIONS]
        if with_extras:
            cases.extend(EXTRA)
        results = []
        for mode, label, question, pages, facts in cases:
            if selected and label not in selected and f"{mode}:{label}" not in selected:
                continue
            timings.clear()
            diagnostics.clear()
            with patch.object(agent, "validated_quotes", lambda *args, fn=agent.validated_quotes:
                              timed("validation_ms", fn, *args)), patch.object(
                                  agent, "grounded_candidates", lambda *args, fn=agent.grounded_candidates:
                                  timed("validation_ms", fn, *args)), patch.object(
                                      agent, "approved_indices", lambda *args, fn=agent.approved_indices:
                                      timed("validation_ms", fn, *args)):
                response = client.post(f"/api/documents/{document}/questions",
                                       json={"question": question, "mode": mode})
            body = response.json()
            answer = body.get("answer", "").lower()
            sources = {source["id"]: source for source in body.get("sources", [])}
            cited = {source["page"] for source in sources.values()}
            quotes = body.get("evidence_quotes", [])
            perf = body.get("performance", {})
            valid = all(q["source_id"] in sources and q["quote"] in sources[q["source_id"]]["excerpt"]
                        for q in quotes)
            passed = response.status_code == 200 and valid and pages <= cited
            if label == "no-evidence":
                passed &= not cited and perf.get("model_calls") == 0
            elif facts:
                passed &= any(fact in answer for fact in facts)
            if label == "comparison":
                passed &= "30" in answer and "45" in answer
            if label == "false-premise":
                passed &= "fourteen years" not in answer or "not" in answer
            if label == "exact":
                passed &= cited == pages
            report = {"mode": mode, "case": label, "status": response.status_code, "pass": bool(passed),
                      "cited_pages": sorted(cited), "actual": perf, "profile": dict(timings),
                      "diagnostic": dict(diagnostics), "answer": body.get("answer"), "error": body.get("detail")}
            results.append(report)
            print(mode, label, response.status_code, bool(passed), timings, flush=True)
        return {"model": settings.gemini_model, "cases": results}


if __name__ == "__main__":
    if env_path := os.getenv("RAG_BENCH_ENV"):
        load_dotenv(env_path)
    settings = Settings.from_env()
    result = measure(settings, "--extras" in sys.argv[2:], set(sys.argv[2:]) - {"--extras"})
    Path(sys.argv[1]).write_text(json.dumps(result, indent=2), encoding="utf-8")
