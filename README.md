# Ask Your PDF — Future AGI Hackathon

Upload a PDF, set a chunk size, and ask questions from a separate HTML page. Answers include citations that open the retrieved passages by PDF page.

Live demo: https://ask-your-pdf-production-7b754cc8.up.railway.app/

This project is a grounded PDF question-answering agent. It extracts and indexes PDF content locally, retrieves relevant passages with MiniLM + FAISS, and sends the final grounded generation through the Future AGI OpenAI-compatible Gateway to Google Gemini. Future AGI Gateway request logs provide visibility into model, provider, latency, tokens, and status.

## Features

- PDF upload, page-aware extraction, chunking, and OCR fallback
- Local MiniLM embeddings with FAISS retrieval
- Grounded answers with PDF-page citations
- Strict evidence mode for reviewed verbatim quotes
- Multi-PDF selection for comparison questions
- Future AGI Gateway routing with direct Gemini configuration retained as fallback
- FastAPI JSON API and simple browser UI
- Railway deployment with persistent document storage

## Run on Windows

Use Python 3.13. From PowerShell in the project directory:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Put your keys in `.env` (never commit this file):

```env
GEMINI_API_KEY=your_google_gemini_key
GEMINI_MODEL=gemini-3.5-flash-lite
FUTURE_AGI_GATEWAY_KEY=your_future_agi_gateway_key
FUTURE_AGI_GATEWAY_BASE_URL=https://gateway.futureagi.com/v1
FUTURE_AGI_MODEL=gemini-3.5-flash-lite
```

`FI_API_KEY` and `FI_SECRET_KEY` are optional Future AGI Observe/tracing credentials; they are separate from the Gateway key. Do not publish any key, secret, password, or uploaded PDF.

```powershell
.\.venv\Scripts\Activate.ps1
python main.py
```

Open [the upload page](http://127.0.0.1:8000/). The first upload downloads and caches MiniLM's 23 MB CPU ONNX export and tokenizer under `.rag-data/models/`. PDFs up to 25 MB and 300 pages are supported.

## Future AGI integration

1. In Future AGI, add a Google Gemini provider key under Gateway → Providers.
2. Add the exact model ID used by the app, such as `gemini-3.5-flash-lite`.
3. Create a Gateway API key restricted to the Google provider and selected model.
4. Set the three `FUTURE_AGI_*` variables above and restart the app.
5. Send a question and verify the request in Future AGI → Gateway → Request Logs. A successful integration shows status `200`, provider `google`, and the selected Gemini model.

The local retrieval step runs before the LLM call. If embeddings fail, no Gateway request is expected because the application has not reached generation yet.

## Railway deployment

The app is deployed at the live demo URL above. Set the same variables in Railway → service → Variables, then redeploy. Railway must contain the Gateway key; a local `.env` does not affect the deployed service.

For a new deployment, use the included `Dockerfile` and persistent `/data` volume. The service starts with `python main.py` and listens on Railway's `PORT`.

## Hackathon submission checklist

- Public GitHub repository with this README
- Live Railway demo URL
- Short demo showing PDF upload, grounded question answering, and Future AGI Request Logs
- Clear problem statement and selected hackathon track
- Explanation of retrieval, citations, and Future AGI Gateway usage

Submit the project from the Future AGI Hacks Spaces dashboard; Future AGI Request Logs are evidence of integration, not the hackathon submission form.

For local English OCR, put [Tesseract's English language data](https://github.com/tesseract-ocr/tessdata_fast/blob/main/eng.traineddata) in `.rag-data/tessdata/eng.traineddata` or set `RAG_TESSDATA` to your tessdata directory. PyMuPDF uses it when a page contains substantial raster content or appears to need OCR. Set `RAG_OCR_LANGUAGE` for other installed languages. The upload API reports pages where extraction or OCR was incomplete. Upload an existing PDF again to take advantage of the updated extraction and section metadata.

## RAG architecture

```text
app/
  api/       FastAPI routes
src/
  core/      RAG agent, embeddings, FAISS, Gemini, settings, and schemas
  utills/    PDF extraction and chunking
  prompt/    Gemini grounding instructions
  ui/        HTML pages, CSS, and JavaScript
tests/       API and retrieval tests
main.py      Application entry point
```

PDF parsing and embedding run locally. New uploads keep page and line boundaries, default to 500 characters per chunk, and target 20% overlap with word-boundary adjustment. Existing indexes remain usable. [Sentence Transformers all-MiniLM-L6-v2](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) embeds chunks and questions. Each PDF has a separate FAISS index and JSON metadata under `.rag-data/faiss/`.

The agent routes physical page references to those pages, separates comparison facets, and combines FAISS cosine ranking with exact query terms. Semantic retrieval uses a cosine floor of `0.20`. Strong lexical matches and explicit page, section, or document overviews have separate eligibility rules. Selected passages still stay within the requested scope and estimated passage-token budget (`RAG_CONTEXT_TOKENS`, default 12,000). Gemini’s reported prompt and output tokens include both generation and review.

**Grounded answer** is the default. It can explain, compare, summarize, and present labeled inferences or locally evaluated arithmetic. **Strict evidence** returns reviewed verbatim PDF quotes only. Both modes use Gemini at `temperature=0.0` and `top_p=0.1`. The server validates source IDs and exact quotes locally, then requests one batched model review for relevance and support. No eligible context means zero model calls. Model review and exact quote matching cannot guarantee factual or semantic correctness.

The answer API reports requested and reviewed pages, section coverage, and extraction issues. The displayed citation pages come from the stored excerpts. A page-constrained request stays on its requested physical PDF pages, including when those pages have no searchable text. Pass `"mode": "strict"` in a question request to opt out of synthesis.

Set `RAG_DEBUG=1` in `.env` and restart the server to log generated queries, similarity scores, selected chunks, page numbers, and the final passages sent to Gemini. Debug logs include PDF excerpts and question text. Leave this setting off when those contents should stay out of server logs.

## API

| Method | Route | Body or purpose |
| --- | --- | --- |
| GET | `/api/health` | Server status |
| GET | `/api/documents` | Local document library |
| POST | `/api/documents` | Multipart `file` and optional `chunk_size` between 100 and 2000 |
| GET | `/api/documents/{id}` | Document name, page and chunk counts, and chunk size |
| DELETE | `/api/documents/{id}` | Archive a local index under `.rag-data/faiss/.trash/` |
| POST | `/api/documents/{id}/questions` | JSON `{"question":"What is the venue?"}` and optional `additional_document_ids` (up to three) |

[Interactive API docs](http://127.0.0.1:8000/docs) are available while the server runs.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The tests cover PDF parsing, FAISS persistence, page constraints, comparison evidence, table rows, section coverage, and citation validation. The document retrieval regressions use MiniLM. The OCR regression requires the language data above. To enable the additional real-model API test, set `$env:TEST_REAL_EMBEDDINGS = "1"` before running the suite.

Run the opt-in live Gemini benchmark on a synthetic PDF with `.\.venv\Scripts\python.exe tests/evaluate_rag.py`. It records retrieved evidence, grounded answer checks, Gemini input/output tokens, and wall-clock latency in `docs/live-evaluation.json`.

Run the deterministic evaluation with `.\.venv\Scripts\python.exe tests/final_evaluate.py`. It writes `docs/local-evaluation.json`. Both scripts accept an optional output path.

Run the opt-in two-mode live suite with `.\.venv\Scripts\python.exe tests/evaluate_modes.py .rag-data/refined-live.json`. Append case labels such as `document conflict` to run only those cases.

The saved reports are the [final audit](docs/RAG_FINAL_AUDIT.md), [implementation report](docs/RAG_IMPLEMENTATION_REPORT.md), [evaluation results](docs/RAG_EVALUATION_RESULTS.json), [test report](docs/RAG_TEST_REPORT.md), and [hackathon walkthrough](docs/HACKATHON_READINESS.md).
