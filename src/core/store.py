import json
import logging
from contextvars import ContextVar
from collections import defaultdict
from dataclasses import asdict
from pathlib import Path
from shutil import rmtree
from tempfile import TemporaryDirectory
from threading import RLock
from time import perf_counter
from uuid import UUID, uuid4

import faiss
import numpy as np

from src.utills.pdf import Chunk

from .config import EMBEDDING_MODEL
from .metrics import active_trace, add_metric
from .retrieval import (
    SearchPlan, distinct_positions, estimated_tokens, exact_lexical_match, lexical_scores,
    rank_chunks, topic_terms,
)
from .schemas import Document, Source

logger = logging.getLogger("uvicorn.error.rag")
MIN_COSINE_SCORE = 0.20
document_owner = ContextVar("document_owner", default=None)


class StorageLimit(ValueError):
    pass

class DocumentNotFound(LookupError):
    pass


class FaissStore:
    def __init__(self, root: Path, debug: bool = False, context_tokens: int = 12000, cloud=None):
        self.base = root
        self.cloud = cloud
        self.debug = debug
        self.context_tokens = context_tokens
        self.lock = RLock()

    @property
    def root(self):
        if self.cloud is None:
            return self.base
        owner = document_owner.get()
        if owner is None:
            raise DocumentNotFound("PDF not found.")
        return self.base / owner

    def check_capacity(self, extra_bytes=0):
        if self.cloud and (sum(1 for _ in self._bundles()) >= self.cloud.documents or
                           sum(path.stat().st_size for path in self.root.glob("*/*")
                               if path.is_file() and not path.is_symlink()) + extra_bytes
                           > self.cloud.storage_mb * 1024**2):
            raise StorageLimit("Your document limit was reached. Remove a PDF before uploading another.")
        if self.cloud and sum(path.stat().st_size for path in self.base.glob("*/*/*")
                              if path.is_file() and not path.is_symlink()) + extra_bytes > self.cloud.total_storage_mb * 1024**2:
            raise StorageLimit("The demo storage limit was reached.")

    def save(self, document: Document, chunks: list[Chunk], embeddings: np.ndarray, fingerprint=""):
        entries = self._normalized(embeddings)
        if len(entries) != len(chunks):
            raise ValueError("An embedding is required for every chunk.")
        index = faiss.IndexFlatIP(entries.shape[1])
        index.add(entries)
        payload = {
            "document": document.model_dump(mode="json"),
            "embedding_model": EMBEDDING_MODEL,
            "fingerprint": fingerprint,
            "chunks": [asdict(chunk) for chunk in chunks],
        }
        self.root.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=self.root) as staging:
            bundle = Path(staging) / "document"
            bundle.mkdir()
            faiss.write_index(index, str(bundle / "index.faiss"))
            (bundle / "metadata.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            self.check_capacity(sum(path.stat().st_size for path in bundle.iterdir()))
            bundle.rename(self.root / str(document.id))

    def get(self, document_id: UUID) -> Document:
        return Document.model_validate(self._metadata(document_id)["document"])

    def _bundles(self):
        with self.lock:
            paths = list(self.root.iterdir()) if self.root.is_dir() else []
            for path in paths:
                try:
                    identifier = UUID(path.name)
                    payload = self._metadata(identifier)
                    if str(identifier) == payload["document"]["id"]:
                        yield payload
                except (DocumentNotFound, ValueError, KeyError, TypeError):
                    continue

    def list_documents(self):
        return sorted((Document.model_validate(item["document"]) for item in self._bundles()),
                      key=lambda doc: (doc.filename.casefold(), str(doc.id)))

    def find_duplicate(self, fingerprint):
        for payload in self._bundles():
            document = payload["document"]
            retryable = any(issue.get("reason") in {"ocr_unavailable_or_failed", "table_detection_failed"}
                            for issue in document.get("extraction_issues", []))
            if payload.get("fingerprint") == fingerprint and not retryable:
                return Document.model_validate(document)
        return None

    def remove(self, document_id):
        with self.lock:
            self._metadata(document_id)
            directory = self.root / str(document_id)
            trash = self.root / ".trash"
            if trash.is_symlink():
                raise OSError("Invalid document archive path.")
            trash.mkdir(exist_ok=True)
            archived = trash / f"{document_id}-{uuid4()}"
            directory.rename(archived)
            if self.cloud:
                rmtree(archived)

    def search(self, document_id: UUID, embeddings: np.ndarray, plan: SearchPlan, *, budget=None):
        with self.lock:
            metadata = self._metadata(document_id)
            index_path = self.root / str(document_id) / "index.faiss"
            if index_path.is_symlink():
                raise DocumentNotFound("PDF not found.")
            index = faiss.read_index(str(index_path))
        if metadata["embedding_model"] != EMBEDDING_MODEL:
            raise ValueError("The PDF must be indexed again with the current model.")
        budget = self.context_tokens if budget is None else budget
        chunks = metadata["chunks"]
        allowed = {i for i, chunk in enumerate(chunks)
                   if (not plan.pages or chunk["page"] in plan.pages)
                   and (not plan.section or plan.section in chunk.get("section", "").casefold())}
        texts = [
            f'{chunk.get("section", "")} {chunk["text"]}' if i in allowed else ""
            for i, chunk in enumerate(chunks)
        ]
        costs = [estimated_tokens(text) for text in texts]
        vector_started = perf_counter()
        similarities, positions = index.search(self._normalized(embeddings), index.ntotal)
        add_metric("vector_ms", round((perf_counter() - vector_started) * 1000, 2))
        rerank_started = perf_counter()
        best_cosine = defaultdict(lambda: -1.0)
        fused = defaultdict(float)
        facet_leaders = []
        for query, scores, order in zip(plan.queries, similarities, positions, strict=True):
            cosine = {pos: float(score) for pos, score in zip(order.tolist(), scores.tolist(), strict=True)
                      if pos in allowed and np.isfinite(score)}
            terms = topic_terms(query)
            # Structural admission is limited to explicit scoped overviews. Otherwise either
            # semantic relevance or a sufficiently specific lexical match is required.
            cosine = {pos: score for pos, score in cosine.items()
                      if plan.scope_overview or score >= MIN_COSINE_SCORE
                      or exact_lexical_match(terms, texts[pos])}
            lexical = lexical_scores(query, [text if pos in cosine else "" for pos, text in enumerate(texts)])
            ranked = rank_chunks(query, texts, list(cosine), lexical=lexical)
            for rank, position in enumerate(ranked):
                best_cosine[position] = max(best_cosine[position], cosine[position])
                fused[position] += 1 / (12 + rank)
            if ranked:
                facet_leaders.append(ranked[0])
                if plan.comparison:
                    primary = chunks[ranked[0]]
                    secondary = next((pos for pos in ranked[1:] if
                                      chunks[pos]["page"] != primary["page"]), None)
                    if secondary is not None:
                        facet_leaders.append(secondary)
            if self.debug:
                logger.info("RAG candidates document=%s query=%r hits=%s", document_id, query, [
                    {"chunk": pos, "page": chunks[pos]["page"], "cosine": round(cosine[pos], 4),
                     "keyword_score": round(lexical.get(pos, 0), 4)}
                    for pos in ranked[:plan.limit]
                ])

        ranked = sorted(fused, key=fused.get, reverse=True)
        eligible = set(ranked)
        if plan.broad or plan.pages or plan.section:
            selected = self._document_positions(chunks, eligible, ranked, costs, budget)
        else:
            # Give each facet a candidate before filling the remaining slots by fused rank.
            limit = plan.limit
            tables = {chunks[pos]["table_id"] for pos in ranked[:limit] if chunks[pos].get("table_id")}
            table_rows = [pos for pos in sorted(eligible) if chunks[pos].get("table_id") in tables]
            candidates = distinct_positions([*facet_leaders, *ranked[:limit], *table_rows, *ranked],
                                            chunks, len(chunks))
            if table_rows:
                anchors = set(distinct_positions([*facet_leaders, *ranked], chunks, limit))
                candidates = [pos for pos in candidates if pos in anchors or pos in table_rows]
            selected = self._within_budget(candidates, costs, limit + len(table_rows), budget)
        sources = [
            Source(id=number, page=chunks[position]["page"], excerpt=chunks[position]["text"],
                   section=chunks[position].get("section", ""), kind=chunks[position].get("kind", "text"))
            for number, position in enumerate(selected, 1)
        ]
        add_metric("rerank_ms", round((perf_counter() - rerank_started) * 1000, 2))
        if self.debug and (trace := active_trace.get()) is not None:
            trace.setdefault("retrieval", []).append({
                "document": metadata["document"]["filename"],
                "indexed_chunks": len(chunks),
                "initial_top_k": plan.limit,
                "chunks": [{"source": source.id, "page": source.page, "cosine": round(best_cosine[pos], 4),
                            "rank_score": round(fused[pos], 4)} for source, pos in zip(sources, selected, strict=True)],
            })
        if self.debug:
            logger.info("RAG selected document=%s chunks=%s", document_id, [
                {"source": source.id, "chunk": pos, "page": source.page,
                 "cosine": round(best_cosine[pos], 4), "text": source.excerpt}
                for source, pos in zip(sources, selected, strict=True)
            ])
        total_pages = metadata["document"]["page_count"]
        indexed_pages = {chunk["page"] for chunk in chunks}
        reviewed = {source.page for source in sources}
        return sources, {
            "scope": "requested_pages" if plan.pages else "requested_section" if plan.section else (
                "all_indexed_text" if len(selected) == len(chunks) else "partial_context"),
            "pages_reviewed": len({source.page for source in sources}),
            "pages_indexed": len(indexed_pages),
            "pages_total": total_pages,
            "requested_pages": list(plan.pages),
            "reviewed_pages": sorted(reviewed),
            "missing_requested_pages": sorted(set(plan.pages) - reviewed),
            "sections_reviewed": len({source.section or f"Page {source.page}" for source in sources}),
            "sections_indexed": len({chunk.get("section") or f'Page {chunk["page"]}' for chunk in chunks}),
            "context_tokens_estimated": sum(costs[position] for position in selected),
            "extraction_issue_pages": sorted({
                issue["page"] for issue in metadata["document"].get("extraction_issues", [])
            }),
            "all_requested_text_reviewed": bool(plan.pages) and len(selected) == len(allowed) and set(plan.pages) <= indexed_pages,
        }

    def _within_budget(self, ranked, costs, limit, budget):
        selected = []
        remaining = budget
        for position in ranked:
            if costs[position] <= remaining:
                selected.append(position)
                remaining -= costs[position]
                if len(selected) == limit:
                    break
        return selected

    def _document_positions(self, chunks, allowed, ranked, costs, budget):
        if sum(costs[i] for i in allowed) <= budget:
            return sorted(allowed)
        sections = defaultdict(list)
        pages = defaultdict(list)
        for position in ranked:
            chunk = chunks[position]
            sections[chunk.get("section") or f'Page {chunk["page"]}'].append(position)
            pages[chunk["page"]].append(position)
        # Reserve a representative per section and per page before supplemental evidence.
        priorities = dict.fromkeys([
            *(group[0] for group in sections.values()),
            *(group[0] for group in pages.values()),
            *ranked,
        ])
        return sorted(self._within_budget(priorities, costs, len(allowed), budget))

    def _metadata(self, document_id: UUID):
        path = self.root / str(document_id) / "metadata.json"
        if path.parent.is_symlink() or path.is_symlink():
            raise DocumentNotFound("PDF not found.")
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError as error:
            raise DocumentNotFound("PDF not found. Upload it to start a new session.") from error

    @staticmethod
    def _normalized(embeddings: np.ndarray) -> np.ndarray:
        vectors = np.array(embeddings, dtype=np.float32, order="C", copy=True)
        faiss.normalize_L2(vectors)
        return vectors
