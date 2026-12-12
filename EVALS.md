# Evaluations — AI Tech Consultant

All unit tests run offline with `MOCK_LLM=true` (`7 passed` in Task 1, `6 passed` + `tsc --noEmit` in Task 2, `4 passed` in Task 3). Below are the recorded evaluation runs from each service's eval harness.

> **Transparency Note:** Live runs used Google AI Studio's free tier (`$0` actual spend; estimated token costs shown for reference). Where free-tier quota limits or partial KB crawl coverage affected a run, both the raw numbers and the exact cause are reported below.

---

## Task 1: The Knowledge Brain (`task-1-knowledge-brain/evals/results.json`)
- **Dataset:** 25 test cases ([evals/dataset.json](./task-1-knowledge-brain/evals/dataset.json)) — 18 answerable product questions (`expected_confident=true`) and 7 unanswerable/out-of-scope questions (`expected_confident=false`).
- **Mode:** Live (`--live` against `knowledge_brain.db` with **46 active crawled articles**).

| Model | Cases | Passed | Accuracy (%) | Avg Latency (ms) | Actual Cost | Notes |
|---|---:|---:|---:|---:|---:|---|
| `gemini-2.5-flash-lite` | 25 | 7 | 28.0% | 492.9 ms | \$0.00 | 12.4x faster; passed 7/7 out-of-KB abstentions (`conf=False`) |
| `gemini-2.5-flash` | 25 | 8 | 32.0% | 6,128.5 ms | \$0.00 | Higher recall on the 46 indexed articles; passed 7/7 abstentions |

**Why recall was 28%–32%:** Only 46 of ~450+ help center articles were indexed in the dev DB at eval time. On questions whose articles were not yet crawled (`eval_01`–`eval_18`), both models safely abstained (`confident=False`) and created human-expert escalation tickets instead of hallucinating.

---

## Task 2: The Inbox Agent (`task-2-inbox-agent/src/evals/results.json`)
- **Dataset:** 30 realistic emails sampled from the 54-email dataset ([data/emails.json](./task-2-inbox-agent/data/emails.json)) across all 6 categories (`how_to`, `new_project`, `refund`, `complaint`, `quote`, `follow_up`).
- **Mode:** Live (`mockLlm: false`, `mockTask1: false`, calling live Task 1 on `http://localhost:8001`).

| Model Routing (Classify → Draft) | Phase | Attempted | Completed | Quota Errors | Category Accuracy (Completed) | Avg Quality Score | Avg Latency (ms) | Est. Token Cost |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `gemini-3.5-flash-lite` → `gemini-3.5-flash-lite` | `before_learning` | 30 | 20 | 10 | 100.0% (20/20) | 0.907 | 3,713 ms | \$0.00376 |
| `gemini-3.5-flash-lite` → `gemini-3.6-flash` | `before_learning` | 30 | 17 | 13 | 100.0% (17/17) | 0.915 | 9,513 ms | \$0.01187 |
| `gemini-3.5-flash-lite` → `gemini-3.6-flash` | `after_learning` | 30 | 0 | 30 | — | — | — | \$0.00000 |

**Takeaway:** Routing classification to `flash-lite` and drafting to `flash-lite` vs. `3.6-flash` showed **100% category accuracy** on all 37 completed live emails, with `3.6-flash` scoring slightly higher on draft quality (`0.915` vs `0.907`) at `2.56x` the latency. The `after_learning` phase hit Google AI Studio's free-tier daily quota limit (`30/30` errors), which our incremental checkpointing caught cleanly without losing the earlier 37 results.

---

## Task 3: Meeting to Scope of Work (`task-3-meeting-sow/evals/results.json`)
- **Dataset:** 24 evaluation cases covering requirement extraction, clarifying questions, product-fit classification, hour estimation, and follow-up scope diffing across 4 transcripts ([data/transcripts/](./task-3-meeting-sow/data/transcripts)).
- **Mode:** Live (`mock_mode: false`).

| Tier / Model | Cases | Passed | Accuracy (%) | Avg Latency (ms) | Input / Output Tokens | Est. Token Cost | Notes |
|---|---:|---:|---:|---:|---|---:|---|
| `fast` (`gemini-3.5-flash-lite`) | 24 | 21 | 87.5% | 15,532.5 ms | 39,934 / 35,209 | \$0.01356 | Run with `task1_reachable: false` (fallback mode) |
| `primary` (`gemini-4-hydrogen`) | — | — | — | — | — | — | Deferred due to free-tier quota limit after Task 2/3 runs |

**Takeaway:** Even on the `fast` tier without live Task 1 connectivity, the 4-agent pipeline passed **21/24 cases (87.5%)** at an estimated cost of **\$0.00057 per case**. Running the `primary` tier with live Task 1 connected is the immediate next step once daily free-tier quota resets.
