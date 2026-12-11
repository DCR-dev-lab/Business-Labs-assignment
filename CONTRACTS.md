# Shared API Contracts — AI Tech Consultant

> **Rule:** Task 1 is the single source of truth for product knowledge. Tasks 2 and 3 **must** call Task 1 over HTTP using `TASK1_API_URL` (`http://localhost:8001`). Never copy Task 1's code into Task 2 or Task 3.

---

## Service Ports
- **Task 1 — The Knowledge Brain (Python / FastAPI):** `http://localhost:8001`
- **Task 2 — The Inbox Agent (TypeScript):** `http://localhost:3002`
- **Task 3 — Meeting to Scope of Work (Python / FastAPI):** `http://localhost:8003`

---

## Task 1 API Contract

### 1. Health Check
`GET /health`
```json
{
  "status": "ok",
  "articles_indexed": 450,
  "images_indexed": 320,
  "last_sync": "2026-12-11T07:00:00Z"
}
```

### 2. Ask a Question (Grounded RAG + Escalation)
`POST /api/v1/ask`

Request:
```json
{
  "question": "How do I configure Stripe recurring payments?",
  "context": "Optional caller context (e.g. email snippet or meeting requirement)",
  "top_k": 5
}
```

Response (`200 OK`):
```json
{
  "answer": "To configure Stripe recurring payments...",
  "confident": true,
  "sources": [
    {
      "title": "Setting Up Stripe Payment Gateway",
      "url": "https://support.brilliantdirectories.com/support/solutions/articles/...",
      "category": "Payments",
      "folder": "Payment Gateways",
      "snippet": "Navigate to Finance > Payment Settings...",
      "image_notes": ["Screenshot shows the 'Enable Recurring' toggle under Gateway Settings"]
    }
  ],
  "escalation_ticket_id": null,
  "model_used": "claude-sonnet-4-5",
  "cost_usd": 0.0018,
  "latency_ms": 920
}
```
> When `confident` is `false`, `answer` should clearly state that the Knowledge Brain does not have a verified answer, and `escalation_ticket_id` should be populated with a newly created human-expert ticket ID.

### 3. Semantic + Keyword Search
`POST /api/v1/search`

Request:
```json
{
  "query": "member search radius filter settings",
  "top_k": 5
}
```

Response (`200 OK`):
```json
{
  "results": [
    {
      "title": "Location Search Radius Settings",
      "url": "https://support.brilliantdirectories.com/support/solutions/articles/...",
      "category": "Search",
      "folder": "Search Settings",
      "content": "Full or chunked article text...",
      "image_descriptions": ["Screenshot showing Default Search Radius dropdown set to 25 miles"],
      "score": 0.91
    }
  ]
}
```

### 4. Resolve Human-Expert Escalation
`POST /api/v1/escalations/{ticket_id}/resolve`

Request:
```json
{
  "answer": "Verified answer from the human expert...",
  "expert_name": "Senior Consultant"
}
```

Response (`200 OK`):
```json
{
  "ticket_id": "esc_123",
  "status": "resolved",
  "indexed_into_memory": true
}
```
