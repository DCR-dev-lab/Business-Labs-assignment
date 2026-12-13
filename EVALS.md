# Evaluations — AI Tech Consultant

All unit tests run offline with `MOCK_LLM=true` (`7 passed` in Task 1, `6 passed` + `tsc --noEmit` in Task 2, `4 passed` in Task 3). Below are the recorded live evaluation runs from each service's eval harness.

> **Transparency Note:** Live runs used Google AI Studio's free tier (`$0` actual spend; estimated token costs shown for reference). Where free-tier RPM/RPD quota limits or partial KB crawl coverage affected a run, both the raw numbers and the exact cause are reported below.

---

## Task 1: The Knowledge Brain (`task-1-knowledge-brain/evals/results.json`)
- **Dataset:** 25 test cases ([evals/dataset.json](./task-1-knowledge-brain/evals/dataset.json)) — 18 answerable product questions (`expected_confident=true`) and 7 unanswerable/out-of-scope questions (`expected_confident=false`).
- **Mode:** Live (`--live` against `knowledge_brain.db` with **215 active crawled articles**).

| Model | Cases | Passed | Accuracy (%) | Avg Latency (ms) | Actual Cost | Notes |
|---|---:|---:|---:|---:|---:|---|
| `gemini-flash-lite-latest` | 25 | 13 | 52.0% | 3,178.0 ms | \$0.00 | 4.8x faster than `gemini-flash-latest`; jumped from 28% (at 46 articles) to 52% (at 215 articles) |
| `gemini-flash-latest` | 25 | 7 | 28.0% | 15,118.2 ms | \$0.00 | Higher latency and free-tier rate throttling during live run |

**Takeaway:** Expanding the polite crawl from 46 to **215 active articles** nearly doubled `gemini-flash-lite-latest` accuracy (28% → 52%), while out-of-KB questions safely returned `confident=False` and created human-expert escalation tickets instead of hallucinating.

---

## Task 2: The Inbox Agent (`task-2-inbox-agent/src/evals/results.json`)
- **Dataset:** 30 realistic emails sampled from the 54-email dataset ([data/emails.json](./task-2-inbox-agent/data/emails.json)) across all 6 categories (`how_to`, `new_project`, `refund`, `complaint`, `quote`, `follow_up`).
- **Mode:** Live (`mockLlm: false`, `mockTask1: false`, calling live Task 1 on `http://localhost:8001`).

| Model Routing (Classify → Draft) | Phase | Attempted | Completed | Quota Errors | Category Accuracy (Completed) | Avg Quality Score | Avg Latency (ms) | Est. Token Cost |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `gemini-3.5-flash-lite` → `gemini-3.5-flash-lite` | `before_learning` | 30 | 20 | 10 | 100.0% (20/20) | 0.907 | 3,713 ms | \$0.00376 |
| `gemini-3.5-flash-lite` → `gemini-3.6-flash` | `before_learning` | 30 | 17 | 13 | 100.0% (17/17) | 0.915 | 9,513 ms | \$0.01187 |
| `gemini-3.5-flash-lite` → `gemini-3.6-flash` | `after_learning` | 30 | 0 | 30 | — | — | — | \$0.00000 |

**Takeaway:** Both model tiers achieved **100% category accuracy** on all 37 completed live emails, with `3.6-flash` scoring slightly higher on draft quality (`0.915` vs `0.907`) at `2.56x` the latency. The `after_learning` phase hit Google AI Studio's free-tier daily quota limit (`30/30` errors), which incremental checkpointing caught cleanly without losing the earlier 37 results.

---

## Task 3: Meeting to Scope of Work (`task-3-meeting-sow/evals/results.json`)
- **Dataset:** 24 evaluation cases covering requirement extraction, clarifying questions, product-fit classification, hour estimation, and follow-up scope diffing across 4 transcripts ([data/transcripts/](./task-3-meeting-sow/data/transcripts)).
- **Mode:** Live (`mock_mode: false`, **`task1_reachable: true`** calling Task 1 at `http://localhost:8001`).

| Tier / Model | Attempted | Completed | Passed | Accuracy (%) | Avg Latency (ms) | Input / Output Tokens | Est. Token Cost | Notes |
|---|---:|---:|---:|---:|---:|---|---:|---|
| `fast` (`gemini-3.5-flash-lite`) | 24 | 24 | 23 | 95.8% | 20,867.8 ms | 55,323 / 40,747 | \$0.01637 | Full 24/24 live run with Task 1 connected |
| `primary` (`gemini-4-hydrogen`) | 24 | 6 | 1 | 4.2% | 11,590.5 ms | 5,949 / 4,313 | \$0.00586 | Hit free-tier quota limit after 6 cases (saved via checkpoint) |

**Takeaway:** Connecting live Task 1 raised `fast` (`gemini-3.5-flash-lite`) accuracy from **87.5% (21/24)** to **95.8% (23/24)** at an estimated cost of **\$0.00068 per case**. Because `fast` hit 95.8% and completed all 24 cases reliably while `primary` hit free-tier quota limits after 6 cases, `fast` is our justified default for Task 3.
