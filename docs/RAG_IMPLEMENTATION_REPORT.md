# Implementation report

## Confirmation and policy revision

- `src/core/retrieval.py` parses supported confirmation forms and searches for the subject. Versioned lookups add a revision facet within the existing hybrid ranker, page scope, eligibility rules and context budget.
- `src/core/gemini.py` and `src/prompt/grounding.py` use a neutral question for both proposal and review. Version guidance asks for an explicit replacement and its effective date. Non-confirmation requests retain their existing answer and review path.
- `src/core/agent.py` gives versioned review the eligible context so it can spot outdated statements. Citation collection still uses the specific locally verified quotes that were approved. Debug mode logs approved and rejected candidate indices.
- `tests/test_premises.py` exercises date, name, number, revision and absent-fact cases in both answer modes, plus hard page scope and fabricated-quote rejection. `tests/evaluate_premises.py` runs the same synthetic policy fixture against Gemini and saves proposal, review, retrieved-page and usage diagnostics.

## Targeted dual-mode optimization

- `src/core/gemini.py` and `src/prompt/grounding.py` distinguish a quantity-based user premise from a conflict between PDF sources. The reviewer uses a neutral value question only when every candidate is an exact declarative quote for the same subject with a different numeric value. The original question still drives retrieval. Corrections require locally matched quotes, model review and server-generated citations.
- Model payloads use compact JSON and omit default passage fields or echoed headings. When shorter, batched review uses a shared exact-quote pool while retaining each cited excerpt in full. Reviewer output is capped at 320 tokens for its index-only response. Sampling remains `temperature=0.0` and `top_p=0.1` for both stages.
- `src/core/agent.py` and `src/core/metrics.py` record proposal, local evidence-validation and review timing independently. `retrieval_ms` remains separate from `embedding_ms`; provider usage totals still include both calls.
- `tests/profile_grounding.py` profiles the same synthetic questions in both modes. `tests/test_api.py` and `tests/test_answer_modes.py` verify the payload, sampling, quote-pool references, stage timings and empty-evidence behavior.

The retrieval algorithms, storage layout, answer modes and frontend are unchanged. No automatic model retry was added.

## Two-mode grounding update

| Files | Change |
| --- | --- |
| `app/api/routes.py`, `src/core/schemas.py`, `src/core/agent.py` | Default grounded mode and explicit strict mode; shared context and deterministic abstention; one structured proposal and at most one batched review. |
| `src/prompt/grounding.py`, `src/core/gemini.py`, `src/core/evidence.py` | Separate proposal and review instructions, conservative sampling, exact quote/ID checks, review index validation, locally evaluated arithmetic, and removal of unapproved items. |
| `src/core/retrieval.py`, `src/core/store.py` | Route-aware eligibility with semantic and lexical admission, hard page/section scope, structural overview retrieval, and retained context budgets. |
| `src/ui/ask.html`, `src/ui/static/ask.js`, `README.md` | Mode selector and distinct presentation of synthesis versus verbatim source evidence. |
| `tests/test_api.py`, `tests/test_document_retrieval.py`, `tests/test_answer_modes.py`, `tests/final_evaluate.py`, `tests/evaluate_modes.py` | Updated fixtures for the structured contract, local regressions and an opt-in live two-mode suite. |
| `docs/RAG_FINAL_AUDIT.md`, `docs/RAG_IMPLEMENTATION_REPORT.md`, `docs/RAG_TEST_REPORT.md`, `docs/RAG_EVALUATION_RESULTS.json` | Current findings and raw evaluation attempts added while retaining historical benchmark results. |

No new external serving components, indexes, or re-embedding are required. Review cost is a second Gemini call only when a structurally valid proposal exists. No broad model retry runs after an unsupported proposal.

## Changes

| Files | Implementation |
| --- | --- |
| `main.py`, `app/api/routes.py`, `src/core/schemas.py` | Local host and origin boundaries, early size admission, security headers, document library and archival removal, bounded explicit multi-PDF question payloads, additive performance fields. |
| `src/core/agent.py`, `src/core/store.py`, `src/core/retrieval.py` | Content-fingerprint reuse, safe index lifecycle, quoted section filtering, router labels, and document-qualified citations. Existing FAISS indexes remain readable. |
| `src/core/embeddings.py`, `src/core/gemini.py`, `src/core/metrics.py` | Bounded query vector cache and request-local timing, actual generation tokens, model calls and paid-tier cost estimates. No extra token-count request is made. |
| `src/core/calculation.py`, `src/prompt/grounding.py` | Verify model-proposed arithmetic locally using a bounded Decimal expression evaluator and numeric operands present in its cited evidence. No expression execution, tools, or external knowledge are supplied to document text. |
| `src/utills/pdf.py` | Conservative two-column ordering, fast path for pages without table drawing paths, and a cap on raster area for OCR. Existing structure-aware chunking and selective OCR retained. |
| `src/ui/ask.html`, `src/ui/upload.html`, `src/ui/static/ask.js`, `upload.js`, `format.js`, `style.css` | Document selector, reversible removal control, upload progress, clickable citations, safe formatting and performance panel while retaining the existing design. |
| `tests/final_evaluate.py`, `tests/browser_smoke.cjs`, evaluation and audit files | Reproducible local evaluation, live browser smoke test and measured results. |

## Operational decisions

- The service binds to `127.0.0.1`. The library is shared by clients on that local instance. Browser requests from another origin cannot modify it; this is not public-host authentication.
- Removal atomically moves the selected index into `.rag-data/faiss/.trash/`. It is hidden from the active library and questions against its former ID return 404. File data is retained for recovery.
- Repeated identical uploads reuse an index when bytes, chunk size, and OCR language match. The first stored display name is preserved. Existing indexes without fingerprints still open.
- Browser-generated answers and excerpts are built from text nodes and allowlisted elements. The renderer supports headings, bold, lists, code and fenced blocks, simple tables, inline math text and internal citation links. It never evaluates generated HTML or follows arbitrary model-provided links.
- The question remains stateless. Gemini receives the current question and evidence, not earlier generated answers. Gemini response streaming was deferred so grounding, source matching and arithmetic verification happen before display. Cross-document source IDs use JSON-mode serialization so UUIDs reach Gemini as strings.
- The default context limit is an estimated passage budget, not a provider token cap. Gemini's output cap is 2,400 tokens per generation. A focused attempt can make a second call when it expands the evidence.
- Standard paid Gemini 3.5 Flash-Lite estimates use $0.30 per million input tokens and $2.50 per million output tokens including thinking. This is an estimate, not a billing statement. [Official Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing#gemini-3.5-flash-lite)

## Remaining work if the scope grows

Use separately authenticated document ownership before exposing the app off-loopback. Add a sandboxed worker for untrusted or high-volume PDFs. For research-grade evaluation, add a larger manually annotated corpus, chunk-level relevance judgments, multi-page tables, formulas, and repeated load trials. If longer documents need exhaustive synthesis, add cited section-level map/reduce rather than expanding a flat context indiscriminately.
