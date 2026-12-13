"""25-case resumable evaluation harness comparing models on accuracy, cost, and latency."""

from __future__ import annotations

import argparse
import asyncio
import json
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from app.config import settings
from app.db import init_db, upsert_article_and_chunks
from app.rag.generator import answer_question
from app.rag.vector_store import VectorStore

EVALS_DIR = Path(__file__).resolve().parent
DATASET_PATH = EVALS_DIR / "dataset.json"
CHECKPOINT_PATH = EVALS_DIR / "checkpoint.json"
RESULTS_PATH = EVALS_DIR / "results.json"

SEED_ARTICLES = [
    {
        "url": "https://support.brilliantdirectories.com/support/solutions/articles/1",
        "title": "Setting Up Stripe Payment Gateway",
        "category": "Payments",
        "folder": "Payment Gateways",
        "content": "Navigate to Finance > Payment Settings and select Stripe. Paste your Live Secret Key and Publishable Key, then save.",
        "image_notes": ["Screenshot shows the Enable Recurring toggle under Gateway Settings."],
    },
    {
        "url": "https://support.brilliantdirectories.com/support/solutions/articles/2",
        "title": "Location Search Radius Settings",
        "category": "Search",
        "folder": "Search Settings",
        "content": "Go to Settings > General Settings > Search Settings to configure the Default Search Radius for city and zip searches.",
        "image_notes": ["Screenshot shows Default Search Radius dropdown set to 25 miles."],
    },
    {
        "url": "https://support.brilliantdirectories.com/support/solutions/articles/3",
        "title": "Member Signup Approval Settings",
        "category": "Members",
        "folder": "Membership Plans",
        "content": "In Finance > Membership Plans, edit a plan and set Signup Status to Manual Approval so new accounts stay pending until approved.",
        "image_notes": [],
    },
    {
        "url": "https://support.brilliantdirectories.com/support/solutions/articles/4",
        "title": "Customizing SEO Templates",
        "category": "SEO",
        "folder": "SEO Templates",
        "content": "Open Settings > SEO Templates to edit dynamic meta title, meta description, and H1 variables for member profile and listing pages.",
        "image_notes": [],
    },
    {
        "url": "https://support.brilliantdirectories.com/support/solutions/articles/5",
        "title": "Automatic Lead Matching",
        "category": "Leads",
        "folder": "Lead Management",
        "content": "Under Interactions > Lead Settings, enable Auto-Match Leads to route incoming inquiries to members matching the selected category and location.",
        "image_notes": [],
    },
    {
        "url": "https://support.brilliantdirectories.com/support/solutions/articles/6",
        "title": "Configuring Custom SMTP",
        "category": "Emails",
        "folder": "Email Settings",
        "content": "Navigate to Settings > Email Settings > SMTP Configuration and enter your SMTP host, port, username, and password (compatible with SendGrid and Mailgun).",
        "image_notes": [],
    },
    {
        "url": "https://support.brilliantdirectories.com/support/solutions/articles/7",
        "title": "Editing Homepage Hero Section",
        "category": "Design",
        "folder": "Design Settings",
        "content": "Open Settings > Design Settings to customize the homepage layout, colors, and hero banner.",
        "image_notes": ["Screenshot shows the 'Edit Hero Section' button under Homepage Settings."],
    },
    {
        "url": "https://support.brilliantdirectories.com/support/solutions/articles/8",
        "title": "Connecting a Custom Domain",
        "category": "Domains",
        "folder": "DNS Setup",
        "content": "Point your domain's A record to the platform IP and set a www CNAME record in your DNS provider before saving the domain in Settings > Domain Manager.",
        "image_notes": [],
    },
    {
        "url": "https://support.brilliantdirectories.com/support/solutions/articles/9",
        "title": "Bulk Importing Members via CSV",
        "category": "Members",
        "folder": "Import & Export",
        "content": "Go to Members > Import Members, download the CSV template, map your columns, and upload the CSV file to import member profiles in bulk.",
        "image_notes": [],
    },
    {
        "url": "https://support.brilliantdirectories.com/support/solutions/articles/10",
        "title": "Generating API Keys",
        "category": "Developer",
        "folder": "API",
        "content": "Navigate to Developer > API Keys and click Generate New Key to authenticate REST API requests for member integrations.",
        "image_notes": [],
    },
    {
        "url": "https://support.brilliantdirectories.com/support/solutions/articles/11",
        "title": "Creating Promo Codes",
        "category": "Payments",
        "folder": "Coupons",
        "content": "Open Finance > Promo Codes, click New Promo Code, and choose percentage or fixed discount for annual or monthly memberships.",
        "image_notes": [],
    },
    {
        "url": "https://support.brilliantdirectories.com/support/solutions/articles/12",
        "title": "Moderating Member Reviews",
        "category": "Members",
        "folder": "Reviews",
        "content": "Under Interactions > Member Reviews, enable Review Moderation so submitted reviews require admin approval before appearing publicly.",
        "image_notes": [],
    },
]


def _load_checkpoint() -> dict[str, dict]:
    if CHECKPOINT_PATH.exists():
        try:
            return json.loads(CHECKPOINT_PATH.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def _save_checkpoint(data: dict[str, dict]) -> None:
    CHECKPOINT_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")


async def _seed_eval_db(db_path: Path, store: VectorStore) -> None:
    await init_db(db_path)
    for idx, art in enumerate(SEED_ARTICLES, start=1):
        cid = f"eval_chunk_{idx}"
        await upsert_article_and_chunks(
            url=art["url"],
            title=art["title"],
            category=art["category"],
            folder=art["folder"],
            content_md=art["content"],
            content_hash=f"hash_{idx}",
            lastmod="2026-12-10",
            chunks=[
                {
                    "chunk_id": cid,
                    "content": art["content"],
                    "image_notes": art["image_notes"],
                    "source_type": "article",
                }
            ],
            db_path=db_path,
        )
        store.upsert_chunks(
            chunk_ids=[cid],
            texts=[f"{art['title']}\n{art['content']}\n{' '.join(art['image_notes'])}".strip()],
            metadatas=[{"article_url": art["url"], "title": art["title"]}],
        )


async def run_model_eval(
    model: str,
    cases: list[dict],
    db_path: Path,
    store: VectorStore,
    delay_seconds: float,
    checkpoint: dict[str, dict],
) -> dict[str, object]:
    passed = 0
    total_cost = 0.0
    latencies: list[int] = []
    failures: list[str] = []
    case_records: list[dict] = []

    for idx, case in enumerate(cases):
        cp_key = f"{model}::{case['id']}"
        if cp_key in checkpoint:
            rec = checkpoint[cp_key]
        else:
            if idx > 0 and delay_seconds > 0:
                await asyncio.sleep(delay_seconds)
            try:
                resp = await asyncio.wait_for(
                    answer_question(
                        question=case["question"],
                        top_k=5,
                        model_override=model,
                        db_path=db_path,
                        vector_store=store,
                    ),
                    timeout=45.0,
                )
                conf_ok = resp.confident == case["expected_confident"]
                kw_ok = True
                if case["expected_confident"] and case["expected_keywords"]:
                    haystack = (
                        resp.answer
                        + " "
                        + " ".join(" ".join(s.image_notes) + " " + s.snippet for s in resp.sources)
                    ).lower()
                    kw_ok = any(kw.lower() in haystack for kw in case["expected_keywords"])

                rec = {
                    "id": case["id"],
                    "category": case["category"],
                    "passed": conf_ok and kw_ok,
                    "confident": resp.confident,
                    "expected_confident": case["expected_confident"],
                    "latency_ms": resp.latency_ms,
                    "cost_usd": resp.cost_usd,
                    "error": None,
                }
            except Exception as exc:
                rec = {
                    "id": case["id"],
                    "category": case["category"],
                    "passed": False,
                    "confident": False,
                    "expected_confident": case["expected_confident"],
                    "latency_ms": 45000,
                    "cost_usd": 0.0,
                    "error": f"{type(exc).__name__}: {exc}",
                }

            checkpoint[cp_key] = rec
            _save_checkpoint(checkpoint)

        case_records.append(rec)
        total_cost += float(rec["cost_usd"])
        latencies.append(int(rec["latency_ms"]))
        if rec["passed"]:
            passed += 1
        else:
            failures.append(
                f"{rec['id']} (conf={rec['confident']}, expected={rec['expected_confident']})"
            )

    n = len(cases) or 1
    return {
        "model": model,
        "cases": len(cases),
        "passed": passed,
        "accuracy_pct": round(100.0 * passed / n, 1),
        "avg_latency_ms": round(sum(latencies) / n, 1),
        "total_cost_usd": round(total_cost, 6),
        "avg_cost_usd": round(total_cost / n, 6),
        "failures": failures,
        "case_results": case_records,
    }


async def main_async(models: list[str], live: bool, delay_seconds: float, reset: bool) -> None:
    cases = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    if not settings.has_active_api_key():
        print(f"ERROR: API key for provider '{settings.llm_provider}' is not set in .env.")
        return

    if reset and CHECKPOINT_PATH.exists():
        CHECKPOINT_PATH.unlink()

    checkpoint = _load_checkpoint()

    if live:
        db_path = settings.db_path
        store = VectorStore(persist_dir=settings.chroma_dir)
        results = [
            await run_model_eval(m, cases, db_path, store, delay_seconds, checkpoint)
            for m in models
        ]
    else:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            tmp_path = Path(tmp)
            db_path = tmp_path / "eval.db"
            store = VectorStore(persist_dir=tmp_path / "chroma")
            await _seed_eval_db(db_path, store)
            results = [
                await run_model_eval(m, cases, db_path, store, delay_seconds, checkpoint)
                for m in models
            ]

    summary_payload = {
        "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "mode": "live" if live else "seeded",
        "models": [
            {k: v for k, v in r.items() if k != "case_results"} for r in results
        ],
        "details": results,
    }
    RESULTS_PATH.write_text(json.dumps(summary_payload, indent=2), encoding="utf-8")

    print("\n| Model | Cases | Passed | Accuracy | Avg Latency (ms) | Total Cost (USD) |")
    print("|---|---:|---:|---:|---:|---:|")
    for r in results:
        print(
            f"| {r['model']} | {r['cases']} | {r['passed']} | {r['accuracy_pct']}% "
            f"| {r['avg_latency_ms']} | ${r['total_cost_usd']:.6f} |"
        )
    for r in results:
        if r["failures"]:
            print(f"\nFailures for {r['model']}: {', '.join(r['failures'])}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Task 1 Knowledge Brain evals")
    parser.add_argument(
        "--models",
        nargs="+",
        default=["gemini-flash-lite-latest", "gemini-flash-latest"],
        help="Models to compare (e.g. gemini-flash-lite-latest gemini-flash-latest)",
    )
    parser.add_argument("--live", action="store_true", help="Run against live crawled DB instead of seeded eval DB")
    parser.add_argument("--delay", type=float, default=1.0, help="Delay in seconds between requests for RPM pacing")
    parser.add_argument("--reset", action="store_true", help="Clear evals/checkpoint.json before running")
    args = parser.parse_args()
    asyncio.run(main_async(args.models, args.live, args.delay, args.reset))


if __name__ == "__main__":
    main()
