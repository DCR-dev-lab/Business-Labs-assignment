"""Evaluation suite (24 cases) comparing model tiers on quality, latency, and cost.

Run offline (MOCK_LLM=true):
    python -m evals.run_evals --mock

Run live against Google AI Studio (requires GEMINI_API_KEY in .env):
    python -m evals.run_evals
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

# Ensure task-3-meeting-sow/ is importable when run as script or module
TASK_DIR = Path(__file__).resolve().parents[1]
if str(TASK_DIR) not in sys.path:
    sys.path.insert(0, str(TASK_DIR))

from app.agents import MeetingSOWPipeline  # noqa: E402
from app.config import Settings  # noqa: E402
from app.task1_client import Task1Client  # noqa: E402
import httpx  # noqa: E402

EVAL_CASES: list[dict[str, Any]] = [
    # --- 12 Initial Discovery -> SOW Evals ---
    {
        "id": "eval_01",
        "type": "sow",
        "client": "MedConnect",
        "transcript": "Client: We need Stripe recurring monthly and annual memberships with a 14-day trial and 25-mile ZIP search.",
        "expected_keywords": ["stripe", "radius", "search"],
        "min_reqs": 2,
    },
    {
        "id": "eval_02",
        "type": "sow",
        "client": "MetroChamber",
        "transcript": "Client: We have 800 local businesses and want a CSV import plus Gold and Silver membership tiers with Stripe billing.",
        "expected_keywords": ["csv", "stripe"],
        "min_reqs": 2,
    },
    {
        "id": "eval_03",
        "type": "sow",
        "client": "LegalPro",
        "transcript": "Client: Attorneys need location search by city and ZIP, plus a HubSpot CRM two-way webhook sync for new leads.",
        "expected_keywords": ["location", "crm"],
        "min_reqs": 2,
    },
    {
        "id": "eval_04",
        "type": "sow",
        "client": "FitCoachHub",
        "transcript": "Client: Trainers need recurring Stripe subscriptions and a 25-mile radius filter so clients find nearby gyms.",
        "expected_keywords": ["stripe", "radius"],
        "min_reqs": 2,
    },
    {
        "id": "eval_05",
        "type": "sow",
        "client": "GreenBuild",
        "transcript": "Client: Migrate 2,000 contractor records via CSV and configure location radius search for homeowners.",
        "expected_keywords": ["csv", "location"],
        "min_reqs": 2,
    },
    {
        "id": "eval_06",
        "type": "sow",
        "client": "TutorMatch",
        "transcript": "Client: Parents search tutors by ZIP radius and pay monthly membership via Stripe recurring billing.",
        "expected_keywords": ["zip", "stripe"],
        "min_reqs": 2,
    },
    {
        "id": "eval_07",
        "type": "sow",
        "client": "PetCareDir",
        "transcript": "Client: Import 500 vet clinics from CSV and sync every new clinic signup to our Salesforce CRM.",
        "expected_keywords": ["csv", "crm"],
        "min_reqs": 2,
    },
    {
        "id": "eval_08",
        "type": "sow",
        "client": "DentalNet",
        "transcript": "Client: Dentists sign up on recurring Stripe plans and patients search within a 25-mile radius.",
        "expected_keywords": ["stripe", "radius"],
        "min_reqs": 2,
    },
    {
        "id": "eval_09",
        "type": "sow",
        "client": "ArtisanMarket",
        "transcript": "Client: We need recurring membership billing, ZIP code radius search, and legacy CSV migration.",
        "expected_keywords": ["membership", "search", "csv"],
        "min_reqs": 3,
    },
    {
        "id": "eval_10",
        "type": "sow",
        "client": "HomeInspectors",
        "transcript": "Client: Inspectors need location search by ZIP and a custom webhook to sync leads to our internal CRM.",
        "expected_keywords": ["location", "crm"],
        "min_reqs": 2,
    },
    {
        "id": "eval_11",
        "type": "sow",
        "client": "WellnessCollective",
        "transcript": "Client: Practitioners need Stripe recurring billing and CSV import of 300 existing profiles.",
        "expected_keywords": ["stripe", "csv"],
        "min_reqs": 2,
    },
    {
        "id": "eval_12",
        "type": "sow",
        "client": "AutoPros",
        "transcript": "Client: Mechanics directory with 25-mile radius search, Stripe recurring tiers, and Salesforce CRM sync.",
        "expected_keywords": ["radius", "stripe", "crm"],
        "min_reqs": 3,
    },
    # --- 12 Follow-Up Change-Order Diff Evals ---
    {
        "id": "eval_13",
        "type": "change_order",
        "client": "MedConnect",
        "followup": "Client: Keep Stripe billing, and we now also need Okta SAML SSO for 300 hospital clinicians.",
        "expect_extra_quote": True,
    },
    {
        "id": "eval_14",
        "type": "change_order",
        "client": "MetroChamber",
        "followup": "Client: Add a native iOS and Android mobile app with push notifications for members.",
        "expect_extra_quote": True,
    },
    {
        "id": "eval_15",
        "type": "change_order",
        "client": "LegalPro",
        "followup": "Client: We also want multi-currency CAD/EUR billing and Zapier invoice webhooks.",
        "expect_extra_quote": True,
    },
    {
        "id": "eval_16",
        "type": "change_order",
        "client": "FitCoachHub",
        "followup": "Client: Let's adjust the default search radius from 25 miles to 15 miles.",
        "expect_extra_quote": True,
    },
    {
        "id": "eval_17",
        "type": "change_order",
        "client": "GreenBuild",
        "followup": "Client: Actually, we need SAML SSO login for enterprise builders.",
        "expect_extra_quote": True,
    },
    {
        "id": "eval_18",
        "type": "change_order",
        "client": "TutorMatch",
        "followup": "Client: Can we add a dedicated mobile app for parents to message tutors?",
        "expect_extra_quote": True,
    },
    {
        "id": "eval_19",
        "type": "change_order",
        "client": "PetCareDir",
        "followup": "Client: Please add Okta SSO for veterinary hospital chains.",
        "expect_extra_quote": True,
    },
    {
        "id": "eval_20",
        "type": "change_order",
        "client": "DentalNet",
        "followup": "Client: Change default search radius filter to 10 miles for dense cities.",
        "expect_extra_quote": True,
    },
    {
        "id": "eval_21",
        "type": "change_order",
        "client": "ArtisanMarket",
        "followup": "Client: Add multi-currency checkout for Canadian and UK artisans.",
        "expect_extra_quote": True,
    },
    {
        "id": "eval_22",
        "type": "change_order",
        "client": "HomeInspectors",
        "followup": "Client: Add Zapier webhook triggers whenever an inspection quote is accepted.",
        "expect_extra_quote": True,
    },
    {
        "id": "eval_23",
        "type": "change_order",
        "client": "WellnessCollective",
        "followup": "Client: We want a mobile app with push reminders for upcoming sessions.",
        "expect_extra_quote": True,
    },
    {
        "id": "eval_24",
        "type": "change_order",
        "client": "AutoPros",
        "followup": "Client: Add SAML SSO for franchise auto shop managers.",
        "expect_extra_quote": True,
    },
]


def _mock_task1() -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok", "articles_indexed": 450})
        if request.url.path == "/api/v1/ask":
            return httpx.Response(200, json={"answer": "Supported in BD Admin settings.", "confident": True, "sources": []})
        if request.url.path == "/api/v1/search":
            return httpx.Response(200, json={"results": [{"title": "BD Built-In Feature", "content": "Built-in setting.", "score": 0.9}]})
        return httpx.Response(404)

    return httpx.MockTransport(handler)


async def evaluate_tier(tier: str, use_mock: bool) -> dict[str, Any]:
    """Run all 24 eval cases on a given model tier ('fast' vs 'primary')."""
    settings = Settings(mock_llm=use_mock, task1_max_retries=0)
    task1 = Task1Client(settings=settings, transport=_mock_task1() if use_mock else None)
    pipeline = MeetingSOWPipeline(settings=settings, task1_client=task1)

    passed = 0
    total_latency_ms = 0
    total_cost_usd = 0.0
    details: list[dict[str, Any]] = []

    # Baseline SOW for change-order evals
    _, _, base_sow, _ = await pipeline.generate_sow(
        transcript="Client: We need Stripe recurring billing and 25-mile ZIP radius search.",
        client_name="BaselineClient",
        model_tier=tier,  # type: ignore[arg-type]
    )

    for case in EVAL_CASES:
        if case["type"] == "sow":
            analysis, fit, sow, metrics = await pipeline.generate_sow(
                transcript=case["transcript"],
                client_name=case["client"],
                model_tier=tier,  # type: ignore[arg-type]
            )
            lat = sum(m.latency_ms for m in metrics)
            cost = sum(m.estimated_cost_usd for m in metrics)
            ok = (
                len(analysis.requirements) >= case["min_reqs"]
                and sow.total_hours > 0
                and sow.estimated_cost_usd > 0
                and len(sow.clarifying_questions) >= 1
            )
        else:
            co, m = await pipeline.generate_change_order(
                base_sow=base_sow,
                followup_transcript=case["followup"],
                followup_meeting_title=f"{case['client']} Follow-Up",
                model_tier=tier,  # type: ignore[arg-type]
            )
            lat = m.latency_ms
            cost = m.estimated_cost_usd
            ok = (co.extra_quote_usd > 0) == case["expect_extra_quote"] and len(co.items) >= 1

        if ok:
            passed += 1
        total_latency_ms += lat
        total_cost_usd += cost
        details.append({"id": case["id"], "passed": ok, "latency_ms": lat, "cost_usd": round(cost, 6)})

    model_name = pipeline.llm.resolve_model(tier)  # type: ignore[arg-type]
    return {
        "tier": tier,
        "model": model_name,
        "cases": len(EVAL_CASES),
        "passed": passed,
        "accuracy": round(passed / len(EVAL_CASES), 3),
        "avg_latency_ms": round(total_latency_ms / len(EVAL_CASES), 1),
        "total_estimated_cost_usd": round(total_cost_usd, 5),
        "details": details,
    }


async def main() -> None:
    parser = argparse.ArgumentParser(description="Run Task 3 24-case model tier evaluation")
    parser.add_argument("--mock", action="store_true", help="Run with MOCK_LLM=true (no API quota used)")
    args = parser.parse_args()

    fast_res = await evaluate_tier("fast", use_mock=args.mock)
    primary_res = await evaluate_tier("primary", use_mock=args.mock)

    summary = {"mock_mode": args.mock, "tiers": [fast_res, primary_res]}
    out_path = TASK_DIR / "evals" / "results.json"
    out_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print("\n=== Task 3 Eval Summary (24 Cases) ===")
    for t in summary["tiers"]:
        print(
            f"Tier={t['tier']:7s} | Model={t['model']:22s} | "
            f"Pass={t['passed']}/{t['cases']} ({t['accuracy']*100:.1f}%) | "
            f"AvgLatency={t['avg_latency_ms']}ms | EstCost=${t['total_estimated_cost_usd']:.5f}"
        )
    print(f"Saved full results to {out_path}")


if __name__ == "__main__":
    asyncio.run(main())
