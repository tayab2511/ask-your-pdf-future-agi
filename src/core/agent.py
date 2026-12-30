import logging
import hashlib
import os
from dataclasses import replace
from time import perf_counter
from uuid import UUID, uuid4

from src.utills.pdf import extract_chunks

from .evidence import approved_indices, grounded_candidates, sources_for, validated_quotes
from .retrieval import generic_document_comparison, plan_search, verification_subject, version_verification
from .metrics import active_trace, add_metric, measure_ms
from .schemas import Answer, AnswerMode, Coverage, Document

logger = logging.getLogger("uvicorn.error.rag")


class RagAgent:
    def __init__(self, store, embedder, llm, debug=False, extractor=extract_chunks):
        self.store = store
        self.embedder = embedder
        self.llm = llm
        self.debug = debug
        self.extractor = extractor

    def ingest(self, filename: str, data: bytes, chunk_size: int) -> Document:
        digest = hashlib.sha256(data).hexdigest()
        profile = f"layout-v1:{chunk_size}:{os.getenv('RAG_OCR_LANGUAGE') or 'eng'}"
        fingerprint = f"{digest}:{profile}"
        with self.store.lock:
            if duplicate := self.store.find_duplicate(fingerprint):
                return duplicate
            self.store.check_capacity()
        document, chunks = self._extract(filename, data, chunk_size)
        embeddings = self.embedder.encode([chunk.text for chunk in chunks])
        with self.store.lock:
            if duplicate := self.store.find_duplicate(fingerprint):
                return duplicate
            self.store.save(document, chunks, embeddings, fingerprint)
        return document

    def _extract(self, filename, data, chunk_size):
        issues = []
        page_count, chunks = self.extractor(data, chunk_size, issues=issues)
        document = Document(
            id=uuid4(), filename=filename, page_count=page_count,
            chunk_count=len(chunks), chunk_size=chunk_size,
            extraction_issues=issues,
        )
        indexed_pages = {chunk.page for chunk in chunks}
        missing = sorted(set(range(1, page_count + 1)) - indexed_pages)
        if missing or issues or self.debug:
            logger.info("RAG extraction document=%s pages=%d indexed_pages=%d textless_pages=%s "
                        "chunks=%d chunk_size=%d replacement_characters=%d",
                        document.id, page_count, len(indexed_pages), missing, len(chunks), chunk_size,
                        sum(chunk.text.count("\ufffd") for chunk in chunks))
            if issues:
                logger.info("RAG extraction issues document=%s issues=%s", document.id, issues)
        return document, chunks

    def ask(self, document_id: UUID, question: str, additional=(), mode: AnswerMode = "grounded") -> Answer:
        started = perf_counter()
        trace = {"model_calls": 0, "generation_ms": 0, "evidence_validation_ms": 0, "review_ms": 0}
        token = active_trace.set(trace)
        try:
            answer = self._ask(document_id, question, additional, mode)
            answer.performance = {**trace, "total_ms": round((perf_counter() - started) * 1000),
                                  "final_chunks": len(trace.get("context", []))}
            answer.performance.pop("context", None)
            return answer
        finally:
            active_trace.reset(token)

    def _ask(self, document_id, question, additional, mode):
        documents = [self.store.get(identifier) for identifier in dict.fromkeys([document_id, *additional])]
        plan = plan_search(question)
        if len(documents) > 1 and plan.comparison and generic_document_comparison(question):
            plan = replace(plan, broad=True, scope_overview=True)
        trace = active_trace.get()
        trace["query_type"] = plan.kind
        if self.debug:
            trace["queries"] = plan.queries
        if self.debug:
            logger.info("RAG search document=%s queries=%r broad=%s top_k=%d",
                        document_id, plan.queries, plan.broad, plan.limit)
        embedding_started = perf_counter()
        embeddings = getattr(self.embedder, "encode_queries", self.embedder.encode)(plan.queries)
        add_metric("embedding_ms", round((perf_counter() - embedding_started) * 1000, 2))
        passages, coverage = self._retrieve(documents, embeddings, plan)
        answer, quotes, citations, conflicts = self._answer(document_id, question, passages, coverage, mode)

        coverage = Coverage.model_validate(coverage)
        if not citations:
            trace["outcome"] = "insufficient_evidence"
            if plan.pages:
                answer = "I couldn't verify an answer from the extracted text on the requested PDF pages."
            elif plan.section:
                answer = "I couldn't verify an answer from the indexed text in the requested section."
            elif coverage.scope == "all_indexed_text":
                answer = "I couldn't verify an answer in the extracted text reviewed across the document."
                if coverage.pages_indexed < coverage.pages_total:
                    answer += " Some PDF pages had no extractable text."
            else:
                answer = ("I couldn't verify an answer from the retrieved passages. "
                          "Other parts of the PDF may contain relevant information.")
        elif plan.broad and coverage.scope != "all_indexed_text":
            answer += "\n\nCoverage: This answer uses a subset of the indexed text."
        if citations and coverage.scope == "all_indexed_text" and coverage.pages_indexed < coverage.pages_total:
            answer += "\n\nCoverage: Some PDF pages had no extractable text."
        if plan.pages and not coverage.all_requested_text_reviewed:
            answer += "\n\nCoverage: Some requested page content was unavailable or outside the context budget."
        if set(coverage.extraction_issue_pages) & set(coverage.reviewed_pages):
            answer += "\n\nCoverage: Some reviewed pages had extraction issues."
        return Answer(answer=answer, sources=citations, coverage=coverage, evidence_quotes=quotes,
                      conflicting_source_ids=conflicts, mode=mode)

    def _retrieve(self, documents, embeddings, plan):
        started = perf_counter()
        if len(documents) == 1:
            result = self.store.search(documents[0].id, embeddings, plan)
        else:
            sources, reports = [], []
            budget = self.store.context_tokens // len(documents)
            for doc in documents:
                hits, coverage = self.store.search(doc.id, embeddings, plan, budget=budget)
                offset = len(sources)
                sources.extend(hit.model_copy(update={"id": offset + counter, "document_id": doc.id,
                                                       "document_name": doc.filename})
                               for counter, hit in enumerate(hits, 1))
                reports.append({"document_id": str(doc.id), "filename": doc.filename, **coverage})
            totals = {key: sum(report[key] for report in reports) for key in
                      ("pages_reviewed", "pages_indexed", "pages_total", "sections_reviewed",
                       "sections_indexed", "context_tokens_estimated")}
            scope = "all_indexed_text" if all(report["scope"] == "all_indexed_text" for report in reports) else (
                "requested_pages" if plan.pages else "requested_section" if plan.section else "partial_context")
            result = sources, {**totals, "scope": scope, "documents": reports,
                               "requested_pages": list(plan.pages),
                               "all_requested_text_reviewed": all(report["all_requested_text_reviewed"]
                                                                  for report in reports)}
        add_metric("retrieval_ms", round((perf_counter() - started) * 1000, 2))
        return result

    def _answer(self, document_id, question, passages, coverage, mode):
        if self.debug:
            logger.info("RAG final context document=%s coverage=%s question=%r passages=%s",
                        document_id, coverage, question, [passage.model_dump() for passage in passages])
        active_trace.get()["context"] = [source.id for source in passages]
        if not passages:
            return "", [], [], []
        check_versions = version_verification(verification_subject(question))
        if mode == "strict":
            with measure_ms("generation_ms"):
                proposal = self.llm.answer(question, passages)
            with measure_ms("evidence_validation_ms"):
                quotes, cited = validated_quotes(proposal, passages)
            candidates = [{"kind": "quote", "evidence": [quote.model_dump()]} for quote in quotes]
            approved = self._review(question, candidates, passages if check_versions else cited)
            quotes = [quote for index, quote in enumerate(quotes) if index in approved]
            answer = "\n\n".join(f"{item.quote}\n[{item.source_id}]" for item in quotes)
            conflicts = []
        else:
            with measure_ms("generation_ms"):
                proposal = self.llm.ground(question, passages)
            with measure_ms("evidence_validation_ms"):
                items = grounded_candidates(proposal, passages)
            candidates = [item.model_dump() for item, _ in items]
            cited = sources_for([quote for item, _ in items for quote in item.evidence], passages)
            approved = self._review(question, candidates, passages if check_versions else cited)
            quotes, lines, conflicts = [], [], []
            for index, (item, text) in enumerate(items):
                if index not in approved:
                    continue
                ids = list(dict.fromkeys(quote.source_id for quote in item.evidence))
                lines.append(f"{text} [{', '.join(map(str, ids))}]")
                quotes.extend(item.evidence)
                if item.kind == "conflict":
                    conflicts.extend(ids)
            answer = "\n\n".join(lines)
        quotes = list({(quote.source_id, quote.quote): quote for quote in quotes}.values())
        return answer, quotes, sources_for(quotes, passages), list(dict.fromkeys(conflicts))

    def _review(self, question, candidates, sources):
        if not candidates:
            return set()
        payload = [{"index": index, **item} for index, item in enumerate(candidates)]
        with measure_ms("review_ms"):
            review = self.llm.review(question, payload, sources)
        with measure_ms("evidence_validation_ms"):
            approved = approved_indices(review, len(candidates))
        if self.debug:
            logger.info("RAG review candidate_count=%d approved=%s rejected=%s",
                        len(candidates), sorted(approved), sorted(set(range(len(candidates))) - approved))
        return approved
