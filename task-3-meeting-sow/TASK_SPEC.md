# Task 3 — Meeting to Scope of Work (Python)

- **Folder:** `task-3-meeting-sow/`
- **Language:** Modern Python (async, type hints, FastAPI, Pydantic). Do NOT mix languages.
- **Port:** `8003`
- **Dependency:** Must call Task 1's API at `TASK1_API_URL` (`http://localhost:8001`). Do NOT copy Task 1's code. See `../CONTRACTS.md`.

## Core Requirements
1. **Multi-Agent Pipeline (one clear job per agent, typed JSON handoffs):**
   - **Transcript Analyst:** Handles long transcripts, extracts requirements, and generates senior-consultant clarifying questions.
   - **Product-Fit Checker:** Calls Task 1's API (`/api/v1/ask`, `/api/v1/search`) to check if a client request can be solved with existing product settings instead of custom code.
   - **Estimator & Scope Writer:** Produces a Scope of Work, exact developer task list with hour estimates, and a client-ready proposal.
   - **Change-Order / Diff Agent:** Compares follow-up meetings against prior scope—showing what changed, what is new, and what falls outside agreed scope (extra quote).
2. **Human Approval Gate & UI:**
   - Simple screen to review SOW, tasks/hours, clarifying questions, proposal, and follow-up diffs. Nothing reaches the client without human approval.
3. **Transcripts & Evals:**
   - Include **3+ realistic client meeting transcripts** (including at least 1 follow-up meeting that changes the first).
   - Run **20–30+ evals** comparing model tiers (e.g., `gemini-2.5-flash-lite` vs. `gemini-2.5-flash`, with Claude-ready adapter) on quality, cost, and speed.
