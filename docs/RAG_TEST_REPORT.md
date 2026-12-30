# Test report

## False-premise confirmation and revisions

On a synthetic reproduction of the reported PDF, both answer modes abstained before the change. Both eligible revision excerpts reached the model, and both produced the exact replacement quote. Review received the original premise and approved zero candidates. After neutral routing, the revision facet ranked page 5 first with cosine 0.5316 and keyword score 4.7185. Page 2 remained eligible. Both modes cited the 45-day replacement and its 5 April 2026 effective date in completed live runs.

| Revision case | Grounded Answer before → after | Strict Evidence before → after |
| --- | ---: | ---: |
| Input / output tokens | 699 / 126 → 964 / 128 | 530 / 48 → 823 / 114 |
| Model calls | 2 → 2 | 2 → 2 |
| Query embedding / retrieval | 160.84 / 16.35 → 126.18 / 21.94 ms | 0.01 / 8.08 → 0.03 / 4.70 ms |
| Proposal / review | 3,684 / 2,242 → 5,247 / 2,790 ms | 2,229 / 2,481 → 2,599 / 2,197 ms |
| End to end | 6,119 → 8,203 ms | 4,720 → 4,804 ms |
| Estimated cost | $0.000525 → $0.000609 | $0.000279 → $0.000532 |

Grounded uses the completed final run. Strict uses the last completed revision run, which used an earlier wording of the same neutral version lookup. Extra review context lets the reviewer check whether another passage supersedes the cited one. These are individual requests and provider latency varies. The paid-tier estimate uses the reported token counts, with zero thinking tokens in these requests.

- **31/31** regression tests passed with real MiniLM enabled. **41/41** local checks passed with all **38/38** annotated evidence targets found.
- Completed live runs covered all ten mode/case combinations for revisions, dates, names, numbers and absent facts. The Grounded numeric answer used “twenty minutes,” which the first rubric scored literally against “20 minutes.” The rubric now accepts both. An absent subject produced zero calls in both modes.
- The pre-final existing dual-mode suite passed **10/11**. The arithmetic answer was numerically correct but lacked one required citation page. The final targeted arithmetic run passed with both pages. OCR and injection checks passed before quota was reached.
- The final premise batch completed five cases and hit Gemini HTTP 429 on five others. The retry was also quota-limited. The separate existing seven-question live benchmark completed its basic question; six more requests were quota-limited. The API returned 503 with a quota message. These attempts are in the [machine-readable results](RAG_EVALUATION_RESULTS.json).
- The neutral route recognizes bounded confirmation patterns. Ambiguous or unsupported phrasing can still use the existing query path. Review can only reason over eligible extracted passages and can still abstain when it cannot verify a correction.

## Targeted optimization

The historical Grounded Answer median of **9.109 s** came from a different eight-question run. The matched comparison uses the same synthetic PDF, questions, model and order before and after. Latencies are medians and usage is summed. The Strict Evidence comparison baseline received HTTP 503, so only its exact-answer case is matched.

| Metric | Grounded Answer before → after (2 cases) | Strict Evidence before → after (1 case) |
| --- | ---: | ---: |
| End to end | 11,109 → 6,270 ms | 11,382 → 9,751 ms |
| Query embedding | 192.36 → 121.54 ms | 0.05 → 0.02 ms |
| Retrieval | 3.86 → 4.19 ms | 4.41 → 2.56 ms |
| Gemini proposal | 4,630.51 → 3,955.02 ms | 5,661.10 → 4,825.16 ms |
| Local evidence validation | 2.81 → 0.52 ms | 0.20 → 0.16 ms |
| Gemini review | 6,275.51 → 2,184.61 ms | 5,713.97 → 4,920.07 ms |
| Input / output / thinking tokens | 1,561 / 309 / 0 → 1,291 / 380 / 0 | 498 / 29 / 0 → 356 / 52 / 0 |
| Model calls | 4 → 4 | 2 → 2 |
| Estimated USD | $0.001241 → $0.001337 | $0.000222 → $0.000237 |

Gemini proposal and review dominated response time. Input fell 17.3% and 28.5% respectively. More output tokens raised the estimated cost in both modes. The small samples, shared query cache and variable provider latency limit generalization. SDK call inspection confirmed temperature 0.0 and top_p 0.1 at proposal and review. Estimates use reported usage at $0.30 per million input tokens and $2.50 per million output tokens including thinking. Failed requests without usage are excluded. [Official Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing#gemini-3.5-flash-lite)

| False premise about a fourteen-year rule | Before | After |
| --- | --- | --- |
| Grounded Answer | Abstained · 9,787 ms · 535 / 87 tokens · 1 call · $0.000378 | Corrected to 30 days, page 1 · 15,424 ms · 678 / 103 tokens · 2 calls · $0.000461 |
| Strict Evidence | Abstained · 3,014 ms · 454 / 5 tokens · 1 call · $0.000149 | Quoted 30 days, page 1 · 8,749 ms · 505 / 55 tokens · 2 calls · $0.000289 |

Both modes also corrected the premise in a separate live run and made zero model calls when a requested page contained no eligible evidence. The live table, cross-document citations, true conflict, screenshot OCR and injection tests passed. The true-conflict rubric now accepts both digits and spelled-out quantities while requiring the conflict classification and both source pages. Summary passed. One Strict Evidence comparison omitted the separate standard-policy page even though the quoted passage contained both values. A repeat passed. One arithmetic response computed the correct result locally from exact quotes but failed the two-page rubric because one quoted passage contained both operands. Other attempts include transient HTTP 503 responses. Correction routing covers the exercised quantity pattern, and semantic review remains model-based.

- Regression suite with MiniLM enabled passed **27/27**.
- Local evaluation passed **41/41**, with **38/38** annotated evidence targets found.
- [Machine-readable results](RAG_EVALUATION_RESULTS.json) include timings, provider token counts and failed attempts.

## Two-mode grounding update

- **27/27** regression tests passed, with real MiniLM enabled.
- **41/41** local evaluation checks passed versus **39/41** with the global cutoff. Both original failures passed: the page-list query and generic multi-document comparison.
- Retrieved **38/38** annotated evidence targets on the local fixture, versus **37/38** with the global cutoff. This is fixture recall, not overall answer accuracy.
- The running HTTP application served both selector options. A request for an unavailable physical page returned zero Gemini calls in both modes.

### Live synthetic checks

| Mode | Latest rubric passes | Expected cited-page coverage | False abstentions | Gemini calls | Input / output tokens | Median API time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Grounded | 7/8 | 7/8 | 1 | 16 | 8,480 / 2,163 | 9,109 ms |
| Strict | 3/3 | 2/2 answerable cases | 0 | 4 | 1,216 / 91 | 3,567 ms |

The mode case sets differ, so the totals are not a like-for-like latency or cost comparison. Counts use the latest attempt per case. [The evaluation JSON](RAG_EVALUATION_RESULTS.json) retains the earlier attempts, including two transient provider 503s. The first comparison check also required a conflict flag for an observed difference. The updated benchmark tests comparison and contradiction separately.

Grounded live passes covered a cited explanation, summary, digital table evidence, same-scope contradiction, ordinary and cross-PDF comparisons, and `45 - 30 = 15` computed locally. The false-premise case abstained safely but did not provide the supported 30-day correction, so it failed that rubric. Strict live passes covered screenshot OCR text, rejection of a malicious instruction embedded in a passage, and abstention with no evidence. A controlled regression test checked rejection of an irrelevant verbatim quote by the review decision.

All returned quotes were checked against their cited excerpts. The evaluation measures expected facts and source pages on a small synthetic set; it does not measure universal accuracy, production latency, or human-adjudicated entailment. The older benchmark below measures a different configuration.

## Executed

| Check | Result |
| --- | --- |
| Python dependency validation | `pip check` found no broken requirements. |
| API and retrieval regression suite | 19 passed, zero failed or skipped, with real MiniLM and OCR enabled. Includes malformed/oversized upload handling, foreign Host/Origin rejection, persistence, two-column ordering, page-only scope, tables, screenshot OCR, conflicting evidence, citation mismatches and Gemini document-ID serialization. |
| Deterministic local evaluation | 41 of 41 checks passed. Twenty-eight are retrieval cases, with 38 of 38 annotated evidence targets found. Other cases test arithmetic, citation validation, duplicate detection, multi-document retrieval, archive-on-remove, a 139-page fixture, and abstention plumbing using a stub. |
| Live Gemini benchmark | 7 of 7 grounded checks passed before and after this audit. Five additional live checks passed for verified arithmetic, an unrelated question, correcting a false premise, ignoring injected instructions, and a comparison citing both PDFs. The first cross-document live attempt caught a UUID serialization failure; the retry passed after fixing it. |
| Real browser | Microsoft Edge via Playwright verified upload, OCR-backed answer, clickable source excerpt, token panel, reload and safe display of code, tables and math text. |
| Real large PDF | The 2,959,528-byte OOP lab manual indexed 139 pages into 799 chunks in 145.8 s. Retrieval for its last page stayed on page 139. One extraction issue was recorded. |
| Dependency and server restart | The final application loaded on loopback. Existing indexes and the browser demo remained available after the restart. |

The 28 local retrieval cases averaged **0.478 page precision** and **1.000 page recall** against the annotated minimum pages. Extra useful pages count against that precision. Median local retrieval plus query embedding was **50.39 ms**. Those figures do not represent end-user answer accuracy or full semantic faithfulness.

## Matched live before/after

The before snapshot already included the previous OCR and retrieval upgrades. Both runs used the same seven synthetic questions and Gemini 3.5 Flash-Lite.

| Metric | Before | After |
| --- | ---: | ---: |
| Grounded rubric passes | 7/7 | 7/7 |
| Expected evidence terms found | 12/12 | 12/12 |
| Gemini input tokens | 4,226 | 4,625 |
| Gemini output tokens | 448 | 546 |
| Gemini generation calls | 7 | 7 |
| Median end-to-end response | 3,251 ms | 3,019 ms |
| Eight-page fixture indexing | 10,568 ms | 4,899 ms |
| Standard paid estimate per seven questions | $0.002388 | $0.002753 |
| Standard paid estimate per question | $0.000341 | $0.000393 |

The current run used **399 more input tokens and 98 more output tokens** with unchanged rubric performance. It returned more detailed comparison and summary answers. Indexing was faster in this run, but the snapshots were single runs and both local warm-up and provider conditions can vary. Treat the latency difference as an observation. [Official Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing#gemini-3.5-flash-lite)

## Chunk-size trial on the 15-page study guide

| Size in characters | Chunks | Local embedding tokens | Four target passages found | Indexing |
| ---: | ---: | ---: | ---: | ---: |
| 350 | 94 | 12,315 | 3/4 | 11.42 s |
| 500 | 66 | 9,642 | 4/4 | 9.86 s |
| 800 | 41 | 9,326 | 3/4 | 8.98 s |

The 500-character default stays in place. These four questions are a tuning sample, not evidence that one size is optimal for every PDF.

## Limits of verification

No production load percentiles, full corpus hallucination or false-abstention rates, multilingual OCR accuracy, public multi-user isolation, or actual billing charges were measured. The false-premise, abstention, arithmetic and injection checks each used a controlled prompt. The browser check verified a single Edge viewport and a reload; it was not a full accessibility or device sweep. The local fixture marks source-page and evidence expectations independently of generated text. See [RAG_EVALUATION_RESULTS.json](RAG_EVALUATION_RESULTS.json) for cases, timings, provider token counts, and outcomes.
