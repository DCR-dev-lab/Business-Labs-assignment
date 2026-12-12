# AI Log — AI Tech Consultant

## Workflow Setup
Used **Antigravity** with a **Base Control Tower thread** (for architecture, `CONTRACTS.md`, `agent.md`, one-command launcher, and docs) plus **three isolated task threads** (one per service) so each thread stayed focused without context bleed.

## 5 Most Useful Prompts
1. **Shared Contract & Multi-Chat Isolation:**
   *"This chat acts as the Base. Build the folder structure, `CONTRACTS.md`, `ai.md`, and `agent.md` so each separate task chat understands the locked HTTP API, ports, and rules in one read without copying Task 1's code."*
2. **Task 1 Hybrid RAG + Polite Crawler:**
   *"Use Hybrid Search (SQLite FTS5 + local ChromaDB/FastEmbed, zero extra API keys) and support `--limit` for fast dev testing while keeping full sitemap + checkpointing as the default."*
3. **Task 2 Strict TypeScript + Safety Gates:**
   *"Use Node.js + Fastify + SQLite + Zod in strict TypeScript on `:3002`, calling live Task 1 at `http://localhost:8001` with bounded retries, versioned learning rules with rollback, and a 20-in-a-row auto-send gate."*
4. **Task 3 Multi-Agent Pipeline + Approval Gate:**
   *"Keep Task 3 pure Python with `static/index.html` on `:8003`. Build 4 single-purpose agents with Pydantic handoffs, check Task 1 for built-in settings vs. custom code, and block `/export` with HTTP 403 until human approval."*
5. **Resumable Eval Failsafes:**
   *"Add hard `asyncio.wait_for` / `AbortSignal.timeout` limits and incremental per-case checkpointing to `run_evals` across all 3 tasks so rate-limit (`429`) or sandbox hangs never wipe completed eval progress."*

## 1 Time I Rejected the AI's Answer (and Why)
- **Context:** Task 1's initial chat proposed using **SQLite FTS5 (BM25) alone** without a vector DB to avoid extra dependencies, and Task 3's first eval run saved **mocked results (`mock_mode: true`, 2.6 ms latency)** in `evals/results.json`.
- **Why I rejected it & what I did instead:**
  1. Pure keyword search (FTS5 alone) misses paraphrased customer questions on unseen test cases, and the rubric lists *"RAG, vector DB or knowledge graph"* as Core for Task 1—so I required **Hybrid Search (FTS5 + local ChromaDB/FastEmbed)**.
  2. Mocked eval numbers (`2.6 ms`, `100%`) are not real measurements—so I required re-running evals with `MOCK_LLM=false` and reporting the real live numbers (including quota errors and partial-crawl recall) honestly in `EVALS.md`.
