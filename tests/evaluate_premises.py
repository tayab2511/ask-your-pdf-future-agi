"""Opt-in live comparison with synthetic policy evidence and stage diagnostics."""
import json
import logging
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import pymupdf
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from main import create_app
from src.core.config import Settings
from src.core.gemini import Gemini


CASES = {
    "revision": ("The current approved retention policy is 90 days, correct? Explain using PDF evidence.", 5, "45 days"),
    "date": ("The audit deadline is 12 June 2026, right?", 3, "18 June 2026"),
    "name": ("The records custodian is Morgan Wells, correct?", 4, "Dana Patel"),
    "number": ("Is the backup interval 90 minutes?", 6, "20 minutes"),
    "absent": ("The orbital docking password is CENTAURI, correct?", None, None),
}


def premise_pdf():
    with pymupdf.open() as pdf:
        for content in (
            "Records Office Handbook",
            "Revision A specifies a retention period of 30 days.",
            "The audit deadline is 18 June 2026.",
            "The records custodian is Dana Patel.",
            "Revision B replaces the 30-day retention period with 45 days, effective 5 April 2026.",
            "The backup interval is 20 minutes.",
        ):
            pdf.new_page().insert_text((45, 70), content)
        return pdf.tobytes()


def run(settings, selected):
    diagnostics = []

    class TracedGemini(Gemini):
        def _generate(self, payload, instructions, schema, **kwargs):
            entry = {"stage": schema.__name__, "payload": payload}
            diagnostics.append(entry)
            raw = super()._generate(payload, instructions, schema, **kwargs)
            entry["response"] = raw
            return raw

    rows = []
    with TemporaryDirectory() as directory:
        client = TestClient(create_app(Settings(Path(directory), settings.gemini_key,
                                               settings.gemini_model, rag_debug=True),
                                       llm=TracedGemini(settings.gemini_key, settings.gemini_model)))
        upload = client.post("/api/documents", files={"file": ("revisions.pdf", premise_pdf())})
        upload.raise_for_status()
        identifier = upload.json()["id"]
        for mode in ("grounded", "strict"):
            for label, (question, page, term) in CASES.items():
                if selected and label not in selected and f"{mode}:{label}" not in selected:
                    continue
                diagnostics.clear()
                response = client.post(f"/api/documents/{identifier}/questions",
                                       json={"mode": mode, "question": question})
                body = response.json()
                sources = {source["id"]: source for source in body.get("sources", [])}
                quotes = body.get("evidence_quotes", [])
                valid = all(q["source_id"] in sources and q["quote"] in sources[q["source_id"]]["excerpt"] for q in quotes)
                answer = body.get("answer", "")
                pages = sorted({source["page"] for source in sources.values()})
                passed = response.status_code == 200 and valid
                if page is None:
                    passed &= not sources and not quotes
                else:
                    normalized = answer.casefold().replace("twenty minutes", "20 minutes").replace("forty-five days", "45 days")
                    passed &= page in pages and term.casefold() in normalized and bool(quotes)
                    if label == "revision":
                        passed &= "5 april 2026" in normalized
                row = {"mode": mode, "case": label, "status": response.status_code, "pass": bool(passed),
                       "pages": pages, "quotes_valid": valid, "answer": answer,
                       "performance": body.get("performance", {}), "error": body.get("detail"),
                       "stages": list(diagnostics)}
                rows.append(row)
                print(mode, label, row["status"], row["pass"], pages, flush=True)
    return {"model": settings.gemini_model, "cases": rows}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    output = run(Settings.from_env(), set(sys.argv[2:]))
    Path(sys.argv[1]).write_text(json.dumps(output, indent=2), encoding="utf-8")
