from threading import Lock
from collections import OrderedDict
import os

import numpy as np

from src.utills.model_files import model_files
from .metrics import add_metric


class EmbeddingUnavailable(RuntimeError):
    pass


class SentenceEmbedder:
    def __init__(self):
        self._runtime = None
        self._lock = Lock()
        self._queries = OrderedDict()

    def encode_queries(self, queries):
        key = tuple(queries)
        with self._lock:
            if key in self._queries:
                self._queries.move_to_end(key)
                add_metric("query_cache_hits", 1)
                return self._queries[key]
        vectors = self.encode(queries)
        with self._lock:
            self._queries[key] = vectors
            if len(self._queries) > 128:
                self._queries.popitem(last=False)
        return vectors

    def _load(self):
        try:
            from onnxruntime import InferenceSession, SessionOptions
            from tokenizers import Tokenizer

            model_path, tokenizer_path = model_files()
            tokenizer = Tokenizer.from_file(str(tokenizer_path))
            # Some Railway builds expose a reduced Tokenizer API without
            # enable_truncation. We enforce the MiniLM limit when batching too.
            if hasattr(tokenizer, "enable_truncation"):
                tokenizer.enable_truncation(max_length=256)
            options = SessionOptions()
            if threads := os.getenv("RAG_RUNTIME_THREADS"):
                options.intra_op_num_threads = int(threads)
                options.inter_op_num_threads = 1
            session = InferenceSession(str(model_path), sess_options=options, providers=["CPUExecutionProvider"])
            return tokenizer, session
        except ModuleNotFoundError as error:
            raise EmbeddingUnavailable(
                "Embedding dependencies are missing. Install requirements.txt in the Python environment running the server.",
            ) from error
        except (OSError, ValueError) as error:
            raise EmbeddingUnavailable(
                "Could not load the MiniLM model. Check the Hugging Face connection and try again.",
            ) from error
        except Exception as error:
            raise EmbeddingUnavailable("The MiniLM runtime could not start. Check the server log.") from error

    def encode(self, texts: list[str]) -> np.ndarray:
        with self._lock:
            if self._runtime is None:
                self._runtime = self._load()
            tokenizer, session = self._runtime

        # Include every overflow window for chunks longer than MiniLM's input limit.
        segments = []
        ranges = []
        if hasattr(tokenizer, "encode_batch"):
            encodings = tokenizer.encode_batch(texts)
        elif hasattr(tokenizer, "encode_batch_fast"):
            encodings = tokenizer.encode_batch_fast(texts)
        else:
            encodings = [tokenizer.encode(text) for text in texts]
        for encoding in encodings:
            start = len(segments)
            segments.extend([encoding, *encoding.overflowing])
            ranges.append((start, len(segments)))
        add_metric("embedding_tokens", sum(len(segment.ids) for segment in segments))

        input_names = {entry.name for entry in session.get_inputs()}
        vectors = []
        for start in range(0, len(segments), 32):
            batch = segments[start:start + 32]
            width = max(len(segment.ids) for segment in batch)
            fields = {
                "input_ids": "ids",
                "attention_mask": "attention_mask",
                "token_type_ids": "type_ids",
            }
            inputs = {}
            for name, field in fields.items():
                if name in input_names:
                    rows = [getattr(segment, field)[:256] for segment in batch]
                    inputs[name] = np.asarray(
                        [row + [0] * (width - len(row)) for row in rows], dtype=np.int64,
                    )
            tokens = session.run(["last_hidden_state"], inputs)[0]
            mask = inputs["attention_mask"][:, :, None].astype(np.float32)
            pooled = (tokens * mask).sum(axis=1) / mask.sum(axis=1).clip(min=1)
            vectors.extend(pooled / np.linalg.norm(pooled, axis=1, keepdims=True).clip(min=1e-12))

        vectors = np.asarray(vectors, dtype=np.float32)
        return np.asarray([vectors[start:end].mean(axis=0) for start, end in ranges], dtype=np.float32)
