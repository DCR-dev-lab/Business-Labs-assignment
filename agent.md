# agent.md — AI Tech Consultant

> Behavioral rules: see [ai.md](./ai.md).  
> Locked HTTP API contract: see [CONTRACTS.md](./CONTRACTS.md).

## 1. Project Overview
**AI Tech Consultant** (`Business Labs_Assignment.pdf`) is a 4-day capstone built as **one connected system** of three independent services that run together with **one command**.

- **Core Rule:** Task 1 is the single source of truth for product knowledge. **Tasks 2 and 3 must call Task 1 over its HTTP API (`TASK1_API_URL`), never copy its code.**
- **Multi-Chat Rule:** Each task is built in its own dedicated chat and folder. Do not modify files outside your assigned task folder.

---

## 2. Architecture & Data Flow

```text
  Public Help Center (sitemap.xml + screenshots)
         │  (polite batch crawl + daily diff + Claude Vision)
         ▼
┌──────────────────────────────────────────────────────────┐
│  Task 1: The Knowledge Brain (Python / FastAPI :8001)    │
│  • Hybrid/Vector RAG + Image Notes                       │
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
 (send / edit / rewrite)│       (must approve before send)
```

---

## 3. Folder Structure & Language Boundaries

| Task | Folder | Language & Stack | Port | Calls Task 1? |
|---|---|---|---|---|
| **Task 1: Knowledge Brain** | `task-1-knowledge-brain/` | **Python** (async, type hints, FastAPI, Pydantic) | `8001` | N/A (is the API) |
| **Task 2: Inbox Agent** | `task-2-inbox-agent/` | **TypeScript** (`strict: true`, Node.js/Next.js, Zod) | `3002` | Yes (`TASK1_API_URL`) |
| **Task 3: Meeting → SOW** | `task-3-meeting-sow/` | **Python** (async, type hints, FastAPI, Pydantic) | `8003` | Yes (`TASK1_API_URL`) |

- **Root Files:** `ai.md`, `agent.md`, `CONTRACTS.md`, `.env.example`, `.gitignore`, `README.md`, `DESIGN.md`, `EVALS.md`, `AI_LOG.md`.
- **Do NOT mix languages** inside any single task.

---

## 4. AI, Model Routing, Prompts & Eval Rules (Project-Specific)

1. **LLM Provider Strategy ($0 Google AI Studio + Claude-Ready Adapter):**
   - **Active Runtime ($0):** Use **Google AI Studio (`GEMINI_API_KEY`)** free tier across all 3 tasks (e.g. `gemini-2.5-flash` for reasoning, Vision, and SOW generation; `gemini-2.5-flash-lite` for fast classification/triage).
   - **Claude-Ready Adapter:** Keep a clean provider interface (`LLM_PROVIDER=gemini|anthropic`) so `anthropic` works out-of-the-box if `ANTHROPIC_API_KEY` is supplied during live review.
   - **Model Routing & Evals:** Compare at least 2 models/tiers (e.g., `gemini-2.5-flash-lite` vs `gemini-2.5-flash`) with **20–30+ evals** per task measuring **accuracy/quality, cost ($0 free tier / estimated token cost), and latency (ms)**.
   - **Rate-Limit & Quota Discipline:** Respect Google AI Studio free-tier RPM limits using bounded concurrency, exponential backoff retries, persistent SQLite caching (never re-index unchanged articles/images), and `MOCK_LLM=true` for unit tests.
2. **Structured Outputs & Versioned Prompts:**
   - All agent outputs must validate against strict schemas (**Pydantic** in Python, **Zod** in TypeScript).
   - Store system prompts with explicit version IDs (e.g., `v1`, `v2`) so improvements are measurable and reversible.
3. **Human-in-the-Loop & Safety Gates:**
   - **Task 1:** Low-confidence queries must return an honest "I don't know" + create a human-expert escalation ticket. Expert answers flow back into memory.
   - **Task 2:** Track `sent_unchanged`, `edited`, `rewritten`. Enable auto-send only after **20 consecutive unedited drafts** of the same category; revoke automatically if quality drops.
   - **Task 3:** Nothing (SOW, estimate, proposal, or change order) reaches a client without explicit human approval.
4. **Retries, Bad Input & Honest Failures:**
   - Handle malformed inputs, timeouts, and Task 1 API downtime gracefully with bounded retries.
   - Log real failures, costs, and latencies honestly for `EVALS.md` and `DESIGN.md`.

---

## 5. UI / UX Conventions (Non-Technical Founder Focus)
- **Simple, clear screens:** No raw JSON dumps or developer jargon in the main UI.
- **Show trust signals:** Citations/article links (Task 1), draft confidence & auto-send status (Task 2), and product-fit savings + scope diff highlights (Task 3).
- **One-click actions:** Send/Edit/Rewrite in Task 2; Approve/Reject/Request Changes in Task 3.

---

## 6. Environment Configuration (`.env`)
*(See `.env.example` — never commit real secrets.)*

| Variable | Purpose | Default |
|---|---|---|
| `LLM_PROVIDER` | Active LLM backend (`gemini` or `anthropic`) | `gemini` |
| `GEMINI_API_KEY` | Google AI Studio free-tier key (LLM + Vision) | *(required for `gemini`)* |
| `ANTHROPIC_API_KEY` | Optional Anthropic key (supported via adapter) | `""` |
| `MOCK_LLM` | Set `true` in unit tests to avoid API calls | `false` |
| `TASK1_PORT` | Port for Task 1 Knowledge Brain | `8001` |
| `TASK2_PORT` | Port for Task 2 Inbox Agent | `3002` |
| `TASK3_PORT` | Port for Task 3 Meeting to SOW | `8003` |
| `TASK1_API_URL` | Base URL Tasks 2 & 3 use to call Task 1 | `http://localhost:8001` |

---

## 7. Per-Task Deliverables Checklist

- **Task 1 (`task-1-knowledge-brain/`):** Polite resumable sitemap crawler + daily diff (add/update/remove) + Claude Vision image indexing + RAG API (`/health`, `/api/v1/ask`, `/api/v1/search`, `/api/v1/escalations/{id}/resolve`) + simple chat/escalation UI + 20–30+ evals.
- **Task 2 (`task-2-inbox-agent/`):** Strict TS email classifier & drafter calling Task 1 API + follow-up tracker + Human UI (`send`, `edit`, `rewrite`) + versioned, undoable learning loop + 20-in-a-row auto-send & rollback + 50+ realistic test emails + 20–30+ evals.
- **Task 3 (`task-3-meeting-sow/`):** Multi-agent pipeline (Transcript Analyst → Product-Fit Checker via Task 1 API → Estimator & Scope Writer → Change-Order Diff Agent) + Human Approval UI + 3+ role-played transcripts (incl. 1 follow-up scope change) + 20–30+ evals.

---

## 8. Run, Build & Test Commands (Verified)
- **One-Command Launch (All 3 Services):** `python start.py` (starts Task 1 `:8001` → waits for `/health` → starts Task 2 `:3002` + Task 3 `:8003`)
- **Task 1 Tests:** `cd task-1-knowledge-brain` → `$env:MOCK_LLM="true"; python -m pytest -v` (`7 passed`)
- **Task 2 Typecheck, Build & Tests:** `cd task-2-inbox-agent` → `npm.cmd run typecheck` (`0 errors`), `npm.cmd run build`, `npm.cmd test` (`6 passed`)
- **Task 3 Tests:** `cd task-3-meeting-sow` → `$env:MOCK_LLM="true"; python -m pytest -v` (`4 passed`)
