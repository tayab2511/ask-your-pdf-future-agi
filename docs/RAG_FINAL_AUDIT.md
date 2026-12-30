# Final RAG audit

## Policy-confirmation false premise

The reproduction used a synthetic PDF with Revision A on page 2 and Revision B on page 5. Before the fix, both passages were eligible. The asserted-value facet gave them cosine scores of 0.6816 and 0.5787 against a 0.20 floor. Both modes proposed the exact Revision B excerpt, and local validation passed it to Gemini review. The reviewer received the original 90-day question and returned an empty approval list in both modes. This caused the abstention. The provider did not report a reason for rejection.

The old detector handled only a narrow quantity-based “why” form. The confirmation path now searches the subject without the asserted value and adds a revision facet for explicitly current or approved policy questions. Selection and review receive a neutral lookup about the governing value and effective date. For those versioned questions, review can see other eligible passages to detect supersession, while each displayed claim still requires its own exact PDF quote. Explicit revision language can establish a replacement and its date. Missing versions or unstated real-world policy status remain outside what the app can verify.

## Targeted dual-mode optimization

The failed false-premise request retrieved the controlling 30-day passage first. Gemini labeled its correctly quoted correction as a document conflict, so local validation rejected it for lacking two conflicting PDF sources. A prompt-only fix then exposed a reviewer failure: the reviewer rejected the affirmative value when asked to explain the original premise. Grounded Answer now requests the exact affirmative sentence as a statement. When a locally verified quote explicitly gives a different numeric value for the same subject, both modes review it against a neutral value lookup. The cited source text still goes to the reviewer, and a document conflict still requires two sources.

The retrieval plan, hard page scope, semantic cosine floor, exact-quote and citation checks, and batched review remain in place. The timing fields now separate retrieval, proposal generation, local evidence validation, and model review. See [the targeted test results](RAG_TEST_REPORT.md#targeted-optimization).

## Current grounding policy

Grounded Answer is the default and Strict Evidence is available in the frontend or as `"mode":"strict"` in the question API. Both validate source IDs and exact quotations before a separate, batched Gemini review. The reviewer checks relevance, support and the surrounding context of the cited excerpts. It is a model-based check and does not establish semantic correctness.

The quote-only baseline's global cosine filter caused two regressions. The page-list question had headings to review but no narrow topic query. The generic multi-document comparison had no meaningful entity names in the wording because the selected PDFs supplied its scope. Explicit overviews now admit structurally scoped context. Other questions require eligible semantic or sufficiently specific lexical evidence. The cosine floor remains 0.20 for semantic admission. The 41-case local suite passed again, including both affected cases, with 38 of 38 labeled evidence targets found.

Strict mode displays verified quotes and source pages. Grounded mode also supports reviewed claims, labeled inferences and conflicts, and labeled arithmetic calculated locally after checking numeric operands against the cited quotes. Missing usable context skips both model stages. Neither mode has a general-knowledge fallback.

The architecture and results below describe the earlier hackathon baseline where they differ from this update. See [the current test results](RAG_TEST_REPORT.md#two-mode-grounding-update).

## Architecture

The loopback FastAPI/Uvicorn server serves the existing HTML and JavaScript interface. PyMuPDF extracts physical-page text, detected table rows and text from selected raster regions via local Tesseract data. The agent embeds chunks with the quantized CPU ONNX export of `sentence-transformers/all-MiniLM-L6-v2`. It pools 384-dimensional vectors, including overflow windows beyond the 256-token input window. Embeddings run in batches of up to 32. FAISS `IndexFlatIP` searches normalized vectors, so its inner product represents cosine similarity. Each PDF has a FAISS file and JSON metadata in `.rag-data/faiss/`. The tested live generator is `gemini-3.5-flash-lite`. Local parsing and embeddings precede the Gemini call.

The upload default stays at 500 **characters**. The range is 100–2,000 characters, with a nominal 20% overlap adjusted at line and word boundaries. Tables are indexed as column-labeled row records. Page, section and content type remain attached to citations. The store uses keyword and semantic rank fusion, a soft cosine threshold of 0.20, and query-specific page or section filtering. The focused starting limit is six passages, or ten for weak retrieval. Multi-part and comparison queries start at twelve. Tables can add sibling rows within the evidence budget. Document-wide analysis prioritizes sections and pages when the whole extracted text does not fit. The default evidence budget is 12,000 **estimated** tokens; Gemini's measured input count includes extra prompt material.

## Feature audit

| Area | Before this audit | After this audit |
| --- | --- | --- |
| PDF upload, index persistence, citation rendering, basic Q&A | Completed and working | Completed and working. API, live Gemini and browser checks passed. |
| Selective local OCR, image text, digital tables, physical page citations | Completed on prior fixtures | Completed and working on the current mixed-page OCR and digital table fixtures. Image-form table geometry remains partial. |
| Multi-column and headings | Partially implemented. Coordinate ordering and bookmark hints existed. | Conservative two-column reading order and existing bookmarks/heading heuristics. Arbitrary layouts remain partial. |
| Multi-PDF storage | Implemented and working by individual document URL | Completed local library, explicit selection of up to four documents, document-qualified citations, and archive-on-remove. |
| Duplicate uploads and embedding reuse | Missing | Completed SHA-256 reuse for the same extraction profile, chunk setting, and OCR language; bounded in-memory query embedding cache. Legacy indexes have no upload fingerprint. |
| Chunk tuning and vector persistence | Completed with limited measurement | Measured three sizes against four guide questions. Retained the default; FAISS and MiniLM retained. |
| Similarity, page filters, hybrid reranking and contradiction handling | Implemented and tested on the prior audit fixtures | Preserved and regression-tested; query types, quoted sections and explicit cross-document evidence added. Keyword scoring is IDF-style, not full BM25. |
| Document-wide processing and abstention | Partial when context exceeded budget | Section-first selection and explicit coverage remain in place. The system reports insufficient reviewed evidence, without guaranteeing that a fact is absent from the PDF. Multi-stage section synthesis is not implemented. |
| Mathematical verification | Missing | Basic operator verification against cited numeric operands is implemented and tested. Semantic operand choices and arbitrary formulas remain partial. |
| Frontend formatting and citations | Broken Markdown display. Excerpts worked. | Safe Markdown subset, code blocks, tables, basic inline math text, clickable citations, real upload progress and library controls. Arbitrary LaTeX and PDF page preview are missing. |
| Debugging and performance | Logs plus an offline benchmark | Browser performance panel with timing, token counts and estimated standard paid cost where supported. Query and ranking details require `RAG_DEBUG=1`. |
| API security and errors | Local binding, PDF validation, environment-only key and grounded prompts | Added host checking, cross-origin mutation rejection, length checks before multipart parsing, CSP and script-free rendering. Loopback is a deployment boundary, not user authentication. |
| Evaluation | 16 regression tests and seven live benchmark cases | See [RAG_TEST_REPORT.md](RAG_TEST_REPORT.md) and [RAG_EVALUATION_RESULTS.json](RAG_EVALUATION_RESULTS.json) for verified counts and methodology. |
| Multi-user authentication, streaming, chat memory, Graph RAG | Missing | Not required for the local demonstration. The app deliberately keeps each question grounded independently. No tenant isolation or public deployment support was added. |

## Key findings

- Scanned answers need OCR at upload time. Legacy FAISS indexes cannot recover pixels absent from stored text. Re-upload those PDFs when testing OCR or table improvements.
- Routing makes literal page constraints a filter rather than a query hint. A missing physical page does not silently return a different page.
- Citation references identify immutable source records. Validation checks source IDs and page attribution. It cannot prove semantic entailment for every generated sentence.
- Real PDFs and model services remain variable. Read the coverage alongside the answer, especially for very large documents or uncertain OCR.
