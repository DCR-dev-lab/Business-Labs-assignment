# AI Tech Consultant

An end-to-end AI Tech Consultant system built in 4 days across three connected services that run together with **one command**.

## What It Does
1. **Task 1 — The Knowledge Brain (`task-1-knowledge-brain/`, Python / FastAPI `:8001`):**
   - Politely crawls `support.brilliantdirectories.com/support/sitemap.xml` with persistent checkpoints and daily add/update/remove diffing.
   - Analyzes article screenshots via Vision and indexes text + image descriptions into a local hybrid search store (SQLite FTS5 + ChromaDB/FastEmbed).
   - Answers questions with source citations, creates human-expert escalation tickets when ungrounded, and feeds resolved answers back into memory.
2. **Task 2 — The Inbox Agent (`task-2-inbox-agent/`, Strict TypeScript / Fastify `:3002`):**
   - Calls Task 1's HTTP API (`/api/v1/ask`, `/api/v1/search`)—never copies Task 1's code.
   - Classifies customer emails across 6 categories, drafts replies in company voice, and tracks follow-ups.
   - Learns versioned, undoable rules from human edits/rewrites and unlocks auto-send after 20 consecutive unedited drafts of the same kind (with automatic rollback on quality drop).
3. **Task 3 — Meeting to Scope of Work (`task-3-meeting-sow/`, Python / FastAPI `:8003`):**
   - Multi-agent pipeline: **Transcript Analyst → Product-Fit Checker (via Task 1 API) → Estimator & Scope Writer → Change-Order Diff Agent**.
   - Turns long meeting transcripts into a Scope of Work, developer task list with hour estimates, and client-ready proposal—identifying built-in settings to save client cost.
   - Diffs follow-up meetings to highlight changed, new, and out-of-scope items, gated behind mandatory human approval.

## Prerequisites
- **Python 3.12+** (with dependencies from `task-1-knowledge-brain/requirements.txt` and `task-3-meeting-sow/requirements.txt`)
- **Node.js 22+** (run `npm install` and `npm run build` in `task-2-inbox-agent/`)
- Copy `.env.example` to `.env` and set `GEMINI_API_KEY` (or `ANTHROPIC_API_KEY` with `LLM_PROVIDER=anthropic`).

## How to Run (One Command)
From the repository root:
```bash
python start.py
```
Then open in your browser:
- **Task 1 (Knowledge Brain & API Docs):** http://localhost:8001 (`/docs`)
- **Task 2 (Inbox Agent):** http://localhost:3002
- **Task 3 (Meeting → SOW & API Docs):** http://localhost:8003 (`/docs`)

## Documentation
- [DESIGN.md](./DESIGN.md) — Architecture, kept/dropped features, model routing, and failure modes.
- [EVALS.md](./EVALS.md) — Quality, cost, and latency benchmarks across all three tasks.
- [AI_LOG.md](./AI_LOG.md) — 5 most useful prompts and 1 rejected AI suggestion.
- [CONTRACTS.md](./CONTRACTS.md) — Locked HTTP API contract between Task 1 and Tasks 2 & 3.
