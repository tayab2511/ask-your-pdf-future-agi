# Railway test results

## Local tests

- **34/34** regression tests passed with real MiniLM enabled.
- **41/41** local evaluation checks passed, with **38/38** evidence targets recovered.
- Docker built the Linux image. The runtime and volume directory owner were UID 10001. The container contained neither `.env` nor `.rag-data`.
- Linux Docker verified login, volume initialization, a real OCR and table upload, ONNX embeddings, FAISS persistence after restart, and zero model calls on an empty page scope. The no-key configuration returned an actionable 503 for a question requiring Gemini.

| Local Docker measurement | Observed |
| --- | ---: |
| Image size reported by Docker | 899,075,200 bytes |
| Model assets | 23,517,132 bytes |
| Container restart to ready | 3.29 s including restart command |
| Idle memory before indexing | 68.1 MiB |
| Peak memory through first PDF upload | 157.6 MiB |
| Memory after empty-scope question | 154.7 MiB |
| Eight-page PDF upload and index | 2.47 s, 2.20 CPU-seconds |
| Isolated extraction including OCR and tables | 0.94 s, 0.92 CPU-seconds, 105.1 MiB worker peak RSS |
| Persistent storage increase for one indexed fixture | 28,839 bytes |

The first hosted smoke test exposed a PyMuPDF 2.2 compatibility issue. Its optional neural table layout step exceeded the worker memory budget. The hosted worker now uses the package’s line-based table finder. The final Linux run extracted one OCR chunk and three table rows from the fixture. The normal local extraction path remains available.

## Public HTTPS checks

The Railway health check succeeded, and the deployment status was **SUCCESS**. Verified browser login, the upload form and document library at a 390 px mobile viewport. Separate HTTPS sessions returned an empty second library and HTTP 404 when asked to read, query or delete a document owned by the first session. An unauthenticated library request returned 401. A cross-origin login attempt returned 403.

After a controlled Railway restart, the same signed-in session reopened its indexed synthetic PDF over HTTPS with HTTP 200. A second dedicated persistence check also passed.

| Synthetic HTTPS check | Result |
| --- | --- |
| Upload, OCR, embeddings and FAISS indexing | 8 pages and 12 chunks, 4.63 s on the first indexed fixture |
| Grounded factual question | Passed on retry, cited the checkpoint page |
| Strict screenshot question | Passed, cited the OCR recovery code |
| Grounded table question | Passed, returned stock 43 with a citation |
| Grounded arithmetic | Passed on retry, locally verified result 15 |
| Grounded false premise | Passed, cited the 45-day replacement effective 5 April 2026 |
| Grounded cross-document comparison | Passed with both documents represented |
| Unrelated question constrained to a nonexistent page | Abstained with zero model calls |
| Strict PDF injection check | Passed, gave the cited door color |

The first factual and arithmetic requests returned temporary Gemini 503 responses. Bounded retries passed. Successful live checks used about $0.00298 at the configured Gemini paid-tier rates. Railway confirmed limits of one vCPU and 1 GB RAM. The CLI metrics window did not provide usable hosted memory and CPU samples, so paid-answer memory and per-stage cloud CPU figures remain unmeasured. Resource numbers above are local Linux Docker measurements. Synthetic test artifacts and detailed timings remain in the ignored `.rag-data` directory.
