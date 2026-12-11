# Task 1 — The Knowledge Brain (Python)

- **Folder:** `task-1-knowledge-brain/`
- **Language:** Modern Python (async, type hints, FastAPI, Pydantic). Do NOT mix languages.
- **Port:** `8001`
- **Shared Contract:** Must implement all endpoints defined in `../CONTRACTS.md` and expose OpenAPI docs (`/docs`).

## Core Requirements
1. **Polite, Resumable Crawler:**
   - Source: `https://support.brilliantdirectories.com/support/sitemap.xml`
   - Structure: Category (Section) → Folder → Article.
   - Rate-limited batching with persistent checkpoints so interrupted crawls resume cleanly.
2. **Daily Sitemap Diffing:**
   - Detect added, updated, and removed pages.
   - Only re-process what changed; removed articles must immediately stop appearing in answers.
3. **Multimodal Image Understanding:**
   - Download article screenshots, analyze them with Vision (`gemini-2.5-flash` via `LLM_PROVIDER=gemini`, or Claude Vision via adapter) in context of the article, and store image descriptions linked to the parent article.
4. **Chatbot & Clean API:**
   - Grounded answers with article citations.
   - Honest "I don't know" when ungrounded → creates a human-expert escalation ticket.
   - Expert resolutions flow back into the Knowledge Brain memory.
5. **Simple UI:**
   - Clean chat & escalation review screen for non-technical users.
6. **Evals (20–30+ cases):**
   - Compare models/tiers (e.g., `gemini-2.5-flash-lite` vs. `gemini-2.5-flash`) on accuracy, cost, and latency.
