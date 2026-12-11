# Task 2 — The Inbox Agent (TypeScript)

- **Folder:** `task-2-inbox-agent/`
- **Language:** Strict TypeScript (`strict: true`, typed end-to-end, Node.js or Next.js, Zod schemas). Do NOT mix languages.
- **Port:** `3002`
- **Dependency:** Must call Task 1's API at `TASK1_API_URL` (`http://localhost:8001`). Do NOT copy Task 1's code. See `../CONTRACTS.md`.

## Core Requirements
1. **Email Triage & Drafting:**
   - Classify incoming emails (`how_to`, `new_project`, `refund`, `complaint`, `quote`, `follow_up`).
   - Query Task 1 (`/api/v1/ask` and `/api/v1/search`) for product facts.
   - Draft replies in the company's voice and track who needs a follow-up.
2. **Human-in-the-Loop UI:**
   - Simple screen where a human can `send_unchanged`, `edit`, or `rewrite` a draft in one click.
3. **Self-Improving Learning Loop:**
   - Learn from every human edit/rewrite in a structured, versioned, measurable, and undoable way.
4. **Auto-Send & Rollback Gate:**
   - After **20 consecutive unedited drafts** of the same kind, enable auto-send for that kind.
   - Automatically revoke auto-send if quality drops.
5. **Dataset & Evals:**
   - Write **50+ realistic customer emails** covering all categories.
   - Run **20–30+ evals** comparing model tiers (e.g., `gemini-2.5-flash-lite` vs. `gemini-2.5-flash`, with Claude-ready adapter) and before/after learning (quality, cost, speed).
