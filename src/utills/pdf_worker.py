"""Run cloud PDF parsing in a bounded child, without provider credentials."""
from dataclasses import asdict
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from .pdf import Chunk, InvalidPdf, extract_chunks


def extract_bounded(data, chunk_size, *, issues, limits):
    env = {key: value for key, value in os.environ.items()
           if key in {"PATH", "SYSTEMROOT", "TEMP", "TMP", "LANG", "RAG_TESSDATA",
                      "TESSDATA_PREFIX", "RAG_OCR_LANGUAGE"}}
    env.update(OMP_NUM_THREADS="1", OMP_THREAD_LIMIT="1")
    try:
        with TemporaryDirectory() as folder:
            output = Path(folder) / "result.json"
            subprocess.run(
                [sys.executable, "-m", "src.utills.pdf_worker", str(chunk_size), str(limits.pages),
                 str(limits.ocr_pages), str(limits.pdf_timeout), str(output)], env=env, input=data,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=limits.pdf_timeout, check=True,
            )
            payload = json.loads(output.read_text(encoding="utf-8"))
    except (subprocess.SubprocessError, ValueError, OSError) as error:
        logging.getLogger("uvicorn.error").warning("PDF worker failed (%s, status=%s).",
                                                   type(error).__name__, getattr(error, "returncode", None))
        raise InvalidPdf("PDF processing exceeded the demo limits or could not finish.") from error
    if "error" in payload:
        raise InvalidPdf(payload["error"])
    issues.extend(payload["issues"])
    return payload["pages"], [Chunk(**chunk) for chunk in payload["chunks"]]


if __name__ == "__main__":
    chunk_size, pages, ocr_pages, timeout = map(int, sys.argv[1:5])
    if sys.platform == "linux":
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (448 * 1024**2, 448 * 1024**2))
        resource.setrlimit(resource.RLIMIT_CPU, (timeout, timeout + 1))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    issues = []
    try:
        count, chunks = extract_chunks(sys.stdin.buffer.read(), chunk_size, issues=issues,
                                       max_pages=pages, max_ocr=ocr_pages)
        if len(chunks) > 2500 or sum(len(chunk.text) + len(chunk.section) for chunk in chunks) > 1_500_000:
            raise InvalidPdf("The PDF exceeds the demo text indexing limit.")
        payload = {"pages": count, "chunks": [asdict(chunk) for chunk in chunks], "issues": issues}
    except InvalidPdf as error:
        payload = {"error": str(error)}
    Path(sys.argv[5]).write_text(json.dumps(payload), encoding="utf-8")
