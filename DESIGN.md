# Design Document — AI Tech Consultant

## 1. The Problem in Plain Words
Small software and service agencies face a 90% price drop: work that billed \$2,000 two years ago now sells for ~\$200 because coding is fast. The bottleneck is no longer writing code—it is everything around it:
1. **Product knowledge:** Finding accurate answers across hundreds of changing help-center articles and UI screenshots.
2. **Customer inbox:** Reading emails, looking up facts, drafting replies in the company voice, and remembering follow-ups.
3. **Scoping meetings:** Turning messy client calls into an exact developer task list, hour estimate, and proposal—and catching scope creep in follow-up meetings.

We built **AI Tech Consultant** as one connected system of three independent services that run with a single command (`python start.py`). Task 1 is the single source of truth; Tasks 2 and 3 call Task 1 over HTTP and never copy its code.

---

## 2. System Architecture & How the 3 Tasks Connect

```text
  Public Help Center (sitemap.xml + screenshots)
         │  (polite batch crawl + daily diff + Vision)
         ▼
┌──────────────────────────────────────────────────────────┐
│  Task 1: The Knowledge Brain (Python / FastAPI :8001)    │
│  • SQLite FTS5 + ChromaDB/FastEmbed Hybrid RAG           │
│  • "I don't know" → Human Expert Ticket → Re-indexed     │
└──────────────▲───────────────────────────▲───────────────┘
               │ HTTP (/api/v1/ask, /search)│
      ┌────────┴────────┐         ┌────────┴────────┐
      ▼                 │         ▼                 │
┌─────────────────────┐ │   ┌───────────────────────────┐
│ Task 2: Inbox Agent │ │   │ Task 3: Meeting → SOW     │
│ (TypeScript :3002)  │ │   │ (Python / FastAPI :8003)  │
│ • Classify & Draft  │ │   │ • Analyst → Fit-Check     │
│ • Learn from Edits  │ │   │ • Estimator → Proposal    │
│ • 20-in-a-row Gate  │ │   │ • Follow-up Diff / Quote  │
└──────────┬──────────┘ │   └─────────────┬─────────────┘
           ▼            │                 ▼
   Human Review UI      │         Human Approval UI
 (send / edit / rewrite)│       (403 export until approved)
```

- **Why strict API separation:** If the help center updates today, Task 1's daily diff updates the index once and both Task 2 and Task 3 immediately use the fresh facts without redeploying or duplicating logic.

---

## 3. Features We Chose (and Why)

### Task 1 — The Knowledge Brain (`task-1-knowledge-brain/`)
- **Why before what:** Help center articles change daily and answers often live inside UI screenshots, while wrong answers destroy client trust.
- **What we built:**
  - **Polite, resumable crawler** (`app/crawler/scraper.py`, `sitemap.py`): Expands `sitemapindex`/`urlset` with rate-limited batches (`0.6s` delay, concurrency `3`), SQLite checkpoints, and daily add/update/remove diffing. Removed articles stop appearing immediately.
  - **Multimodal Vision indexing** (`app/crawler/vision.py`): Analyzes article screenshots in context of the article and indexes those descriptions alongside text chunks.
  - **Hybrid RAG** (`app/rag/vector_store.py`, `retriever.py`): Combines SQLite FTS5 (BM25) with local ChromaDB + FastEmbed (`BAAI/bge-small-en-v1.5`) so paraphrased queries still match without paid embedding APIs.
  - **Honest escalation loop** (`app/rag/escalations.py`): When confidence is low, Task 1 says it does not know and creates a human-expert ticket; resolving the ticket indexes the expert's answer back into memory.

### Task 2 — The Inbox Agent (`task-2-inbox-agent/`)
- **Why before what:** Support teams need speed without risking embarrassing or wrong automated emails.
- **What we built:**
  - **Strict TypeScript + Zod** (`src/schemas.ts`, `src/agent.ts`): Classifies 6 email categories (`how_to`, `new_project`, `refund`, `complaint`, `quote`, `follow_up`), calls Task 1 over HTTP (`src/task1Client.ts`), and tracks follow-ups.
  - **Versioned, undoable learning** (`src/db.ts`): Human `edit` and `rewrite` actions extract concise rules into versioned prompt rules that can be rolled back in one click.
  - **20-in-a-row auto-send gate:** Unlocks auto-send for a category only after 20 consecutive unedited drafts, revokes it immediately on any human edit, and never auto-sends `complaint` or `refund` emails.

### Task 3 — Meeting to Scope of Work (`task-3-meeting-sow/`)
- **Why before what:** Clients speak loosely ("make search better"), and building custom code when a built-in product setting already exists wastes client budget.
- **What we built:**
  - **4-Agent Pipeline** (`app/agents.py`):
    1. **Transcript Analyst:** Chunks long transcripts with overlap and extracts requirements + senior-consultant clarifying questions.
    2. **Product-Fit Checker:** Queries Task 1's API to classify each requirement as `built_in_setting`, `partial_config`, `custom_code`, or `unknown` and estimates hours saved.
    3. **Estimator & Scope Writer:** Generates exact developer tasks, hour estimates, cost, and a client-ready Markdown proposal.
    4. **Change-Order Diff Agent:** Compares follow-up transcripts against the agreed SOW (`unchanged`, `modified`, `new_in_scope`, `out_of_scope_extra`, `removed`) and computes extra quote hours.
  - **Hard Human Approval Gate** (`app/main.py`): `/api/v1/projects/{id}/export` returns `HTTP 403` until a human approves the SOW or Change Order.

---

## 4. Features We Dropped (and Why)
1. **Paid external vector DB & paid embedding APIs (Pinecone / OpenAI embeddings):** Dropped to keep runtime cost at \$0 and avoid extra API keys; local ChromaDB + FastEmbed + SQLite FTS5 runs locally with zero network dependency.
2. **Next.js frontend for Tasks 1–3:** Dropped in favor of lightweight static single-page UIs served directly by FastAPI (Tasks 1 & 3) and Fastify (Task 2). This eliminated build complexity and kept Task 1 and Task 3 100% pure Python.
3. **Real IMAP/SMTP email sending in Task 2:** Dropped to avoid storing live email credentials and risking accidental emails to real customers during testing; replaced with a 54-email realistic dataset + HTTP ingest API.
4. **Live audio transcription (Whisper) in Task 3:** Dropped so the pipeline focuses on long-text transcript reasoning, product-fit checking, and scope diffing rather than audio file formats.

---

## 5. Model Choices & Routing
- **Runtime Strategy (\$0 Google AI Studio + Claude-Ready Adapter):** We architected all 3 services with a provider adapter (`LLM_PROVIDER=gemini|anthropic`) and `MOCK_LLM=true` for offline unit tests. Because we ran with a \$0 API budget, live runs used Google AI Studio free-tier Gemini models while keeping `anthropic` SDK support wired for Claude (`claude-haiku-4-5` / `claude-sonnet-4-5`) if an `ANTHROPIC_API_KEY` is provided.
- **Tiered Routing:**
  - **Fast tier** (`gemini-flash-lite-latest` / `gemini-3.5-flash-lite`) handles high-volume RAG, email classification, and multi-agent SOW generation (**52%** live recall in Task 1 at `3,178 ms`, **100%** category accuracy in Task 2 at `3,713 ms`, and **95.8%** in Task 3 with live Task 1 connected).
  - **Standard/Reasoning tier** (`gemini-flash-latest` / `gemini-3.6-flash` / `gemini-4-hydrogen`) was benchmarked for draft quality and deeper reasoning (`0.915` vs `0.907` draft quality in Task 2), but hit free-tier RPM/RPD throttling much sooner—making the fast tier our justified default.

---

## 6. What Breaks & What We Would Build Next
### What Breaks Today (Honest Limits)
1. **Partial KB Crawl Coverage:** **215 active articles** were indexed in `knowledge_brain.db` (out of the full ~450+ help center). In Task 1's live eval, questions outside those 215 articles correctly returned `confident=False` (creating escalation tickets) rather than hallucinating, which capped live recall at 52%.
2. **Free-Tier Quota Exhaustion:** Running 24–30 multi-step live evals back-to-back on Google AI Studio's free tier hit RPM/RPD limits (causing `30/30` errors on Task 2's `after_learning` phase and stopping Task 3's `primary` tier after `6/24` cases). Incremental checkpointing preserved all completed results without crashing.
3. **Windows Smart App Control on Python 3.14:** Unsigned `.pyd` extensions (e.g., `_pybase64.cp314-win_amd64.pyd`) triggered Windows warnings; Python fell back cleanly for unit tests, though sandboxed execution can hang on `fastembed` initialization.

### What We Would Build Next
1. Complete the full 450+ article sitemap crawl + Vision pass once and schedule the daily diff job via cron/Task Scheduler.
2. Add live Anthropic Claude eval runs (`claude-haiku-4-5` vs `claude-sonnet-4-5`) with prompt caching enabled.
3. Connect Task 2 to real Gmail/Outlook webhooks (behind the same 20-in-a-row gate) and add PDF export for Task 3 proposals.
