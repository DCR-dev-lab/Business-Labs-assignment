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


def _dynamic_case_timeout_s(case: dict[str, Any], tier: str) -> float:
    """Compute a dynamic per-case failsafe timeout based on task complexity and model tier."""
    tier_multiplier = 1.75 if tier == "primary" else 1.0
    if case["type"] == "sow":
        # SOW runs Analyst + Product-Fit (per req) + Estimator; scale by min_reqs
        base_s = 65.0 + 15.0 * max(1, int(case.get("min_reqs", 2)))
    else:
        # Change-Order runs 1 agent (ChangeOrderDiffAgent)
        base_s = 40.0
    return round(base_s * tier_multiplier, 1)


async def _run_single_case(
    pipeline: MeetingSOWPipeline,
    base_sow: Any,
    case: dict[str, Any],
    tier: str,
) -> tuple[bool, int, float, int, int]:
    """Execute one eval case and return (passed, latency_ms, cost_usd, in_tok, out_tok)."""
    if case["type"] == "sow":
        analysis, _fit, sow, metrics = await pipeline.generate_sow(
            transcript=case["transcript"],
            client_name=case["client"],
            model_tier=tier,  # type: ignore[arg-type]
        )
        lat = sum(m.latency_ms for m in metrics)
        cost = sum(m.estimated_cost_usd for m in metrics)
        in_tok = sum(m.input_tokens for m in metrics)
        out_tok = sum(m.output_tokens for m in metrics)
        ok = (
            len(analysis.requirements) >= case["min_reqs"]
            and sow.total_hours > 0
            and sow.estimated_cost_usd > 0
            and len(sow.clarifying_questions) >= 1
        )
        return ok, lat, cost, in_tok, out_tok

    co, m = await pipeline.generate_change_order(
        base_sow=base_sow,
        followup_transcript=case["followup"],
        followup_meeting_title=f"{case['client']} Follow-Up",
        model_tier=tier,  # type: ignore[arg-type]
    )
    ok = (co.extra_quote_usd > 0) == case["expect_extra_quote"] and len(co.items) >= 1
    return ok, m.latency_ms, m.estimated_cost_usd, m.input_tokens, m.output_tokens


def _save_results_incremental(
    out_path: Path,
    use_mock: bool,
    existing_by_tier: dict[str, Any],
) -> None:
    """Persist evals/results.json atomically after each case."""
    ordered = [existing_by_tier[k] for k in ("fast", "primary") if k in existing_by_tier]
    out_path.write_text(
        json.dumps({"mock_mode": use_mock, "tiers": ordered}, indent=2),
        encoding="utf-8",
    )


def _summarize_tier(
    *,
    tier: str,
    model_name: str,
    task1_reachable: bool,
    details: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build tier summary dict from per-case detail records."""
    total = len(details)
    passed = sum(1 for d in details if d.get("passed"))
    total_lat = sum(int(d.get("latency_ms", 0)) for d in details)
    total_in = sum(int(d.get("input_tokens", 0)) for d in details)
    total_out = sum(int(d.get("output_tokens", 0)) for d in details)
    total_cost = sum(float(d.get("cost_usd", 0.0)) for d in details)
    return {
        "tier": tier,
        "model": model_name,
        "task1_reachable": task1_reachable,
        "cases": len(EVAL_CASES),
        "completed": total,
        "passed": passed,
        "accuracy": round(passed / len(EVAL_CASES), 3),
        "avg_latency_ms": round(total_lat / max(1, total), 1),
        "total_input_tokens": total_in,
        "total_output_tokens": total_out,
        "total_estimated_cost_usd": round(total_cost, 5),
        "details": details,
    }


async def evaluate_tier(
    tier: str,
    use_mock: bool,
    *,
    out_path: Path,
    existing_by_tier: dict[str, Any],
    fresh: bool = False,
) -> dict[str, Any]:
    """Run all 24 eval cases on a given model tier ('fast' vs 'primary') with per-case checkpointing."""
    settings = Settings(
        mock_llm=use_mock,
        task1_max_retries=1,
        llm_max_retries=1,
        llm_call_timeout_seconds=45.0,
        max_concurrent_llm_calls=1 if not use_mock else 3,
    )
    task1 = Task1Client(settings=settings, transport=_mock_task1() if use_mock else None)
    pipeline = MeetingSOWPipeline(settings=settings, task1_client=task1)
    model_name = pipeline.llm.resolve_model(tier)  # type: ignore[arg-type]

    task1_reachable = False
    try:
        h = await task1.health()
        task1_reachable = h.get("status") == "ok"
    except Exception:
        task1_reachable = False

    prior_details: list[dict[str, Any]] = []
    if not fresh and tier in existing_by_tier:
        prior_details = list(existing_by_tier[tier].get("details", []))
    done_by_id: dict[str, dict[str, Any]] = {
        d["id"]: d for d in prior_details if d.get("passed") or "error" not in d
    }

    # Baseline SOW for change-order evals (with failsafe + fallback so 429 doesn't abort the tier)
    base_timeout = 90.0 if tier == "primary" else 60.0
    try:
        _, _, base_sow, _ = await asyncio.wait_for(
            pipeline.generate_sow(
                transcript="Client: We need Stripe recurring billing and 25-mile ZIP radius search.",
                client_name="BaselineClient",
                model_tier=tier,  # type: ignore[arg-type]
            ),
            timeout=base_timeout,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"  [{tier}] Baseline SOW fallback due to: {exc}", flush=True)
        from app.schemas import SOWDeliverable, SOWPackage

        base_sow = SOWPackage(
            version=1,
            project_title="Baseline Directory Launch",
            client_name="BaselineClient",
            executive_summary="Stripe recurring billing and 25-mile ZIP radius search.",
            in_scope_deliverables=[
                SOWDeliverable(title="Stripe Recurring Billing", description="Monthly/annual Stripe plans."),
                SOWDeliverable(title="25-Mile ZIP Radius Search", description="Location search filter."),
            ],
            total_hours=10.0,
            hourly_rate_usd=125.0,
            estimated_cost_usd=1250.0,
            client_proposal_markdown="# Baseline SOW",
        )

    details: list[dict[str, Any]] = []
    for idx, case in enumerate(EVAL_CASES, start=1):
        if case["id"] in done_by_id:
            entry = done_by_id[case["id"]]
            details.append(entry)
            print(f"  [{tier} {idx}/{len(EVAL_CASES)}] {case['id']} -> CACHED ({'PASS' if entry['passed'] else 'FAIL'})", flush=True)
            continue

        ok = False
        lat = 0
        cost = 0.0
        in_tok = 0
        out_tok = 0
        err_msg: str | None = None
        case_timeout = _dynamic_case_timeout_s(case, tier)
        try:
            ok, lat, cost, in_tok, out_tok = await asyncio.wait_for(
                _run_single_case(pipeline, base_sow, case, tier),
                timeout=case_timeout,
            )
        except asyncio.TimeoutError:
            lat = int(case_timeout * 1000)
            err_msg = f"Dynamic failsafe timeout ({case_timeout}s)"
            ok = False
        except Exception as exc:  # noqa: BLE001
            err_msg = str(exc)
            ok = False

        entry = {
            "id": case["id"],
            "type": case["type"],
            "timeout_s": case_timeout,
            "passed": ok,
            "latency_ms": lat,
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "cost_usd": round(cost, 6),
        }
        if err_msg:
            entry["error"] = err_msg
        details.append(entry)

        # Checkpoint incrementally after every single case
        existing_by_tier[tier] = _summarize_tier(
            tier=tier,
            model_name=model_name,
            task1_reachable=task1_reachable,
            details=details,
        )
        _save_results_incremental(out_path, use_mock, existing_by_tier)

        status_str = "PASS" if ok else f"FAIL ({err_msg or 'assertion'})"
        print(f"  [{tier} {idx}/{len(EVAL_CASES)}] {case['id']} -> {status_str} ({lat}ms)", flush=True)
        if not use_mock and tier == "primary":
            await asyncio.sleep(2.0)

    tier_summary = _summarize_tier(
        tier=tier,
        model_name=model_name,
        task1_reachable=task1_reachable,
        details=details,
    )
    existing_by_tier[tier] = tier_summary
    _save_results_incremental(out_path, use_mock, existing_by_tier)
    return tier_summary


async def main() -> None:
    parser = argparse.ArgumentParser(description="Run Task 3 24-case model tier evaluation")
    parser.add_argument("--mock", action="store_true", help="Run with MOCK_LLM=true (no API quota used)")
    parser.add_argument(
        "--tier",
        choices=["both", "fast", "primary"],
        default="both",
        help="Which model tier(s) to evaluate",
    )
    parser.add_argument(
        "--fresh",
        action="store_true",
        help="Ignore existing results.json and run all cases from scratch",
    )
    args = parser.parse_args()

    out_path = TASK_DIR / "evals" / "results.json"
    existing_by_tier: dict[str, Any] = {}
    if not args.fresh and out_path.exists():
        try:
            prev = json.loads(out_path.read_text(encoding="utf-8"))
            if bool(prev.get("mock_mode")) == bool(args.mock):
                for t in prev.get("tiers", []):
                    existing_by_tier[t["tier"]] = t
        except Exception:
            existing_by_tier = {}

    tiers_to_run = ["fast", "primary"] if args.tier == "both" else [args.tier]
    for tier_name in tiers_to_run:
        await evaluate_tier(
            tier_name,
            use_mock=args.mock,
            out_path=out_path,
            existing_by_tier=existing_by_tier,
            fresh=args.fresh,
        )

    summary = json.loads(out_path.read_text(encoding="utf-8"))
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
