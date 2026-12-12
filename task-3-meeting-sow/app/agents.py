"""4-Agent Meeting-to-SOW pipeline with typed Pydantic handoffs."""

from __future__ import annotations

import asyncio
import uuid
from typing import Literal, Optional

from app.config import Settings, get_settings
from app.llm import LLMClient
from app.prompts import (
    CHANGE_ORDER_DIFF_SYSTEM,
    ESTIMATOR_SCOPE_WRITER_SYSTEM,
    PRODUCT_FIT_SYNTHESIS_SYSTEM,
    TRANSCRIPT_ANALYST_SYSTEM,
)
from app.schemas import (
    ChangeOrderReport,
    ClarifyingQuestion,
    DeveloperTask,
    LLMMetrics,
    ProductFitItem,
    ProductFitReport,
    RequirementItem,
    SOWDeliverable,
    SOWPackage,
    ScopeDiffItem,
    Task1SourceRef,
    TranscriptAnalysis,
)
from app.task1_client import Task1Client


def chunk_transcript(text: str, max_chars: int = 8000, overlap_chars: int = 300) -> list[str]:
    """Split long transcripts cleanly at line boundaries so no speaker turn is lost."""
    stripped = text.strip()
    if len(stripped) <= max_chars:
        return [stripped]

    lines = stripped.splitlines()
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0

    for line in lines:
        line_len = len(line) + 1
        if current and current_len + line_len > max_chars:
            chunk_text = "\n".join(current)
            chunks.append(chunk_text)
            # Keep tail lines for overlap
            overlap: list[str] = []
            ov_len = 0
            for prev_line in reversed(current):
                if ov_len + len(prev_line) + 1 > overlap_chars:
                    break
                overlap.insert(0, prev_line)
                ov_len += len(prev_line) + 1
            current = overlap
            current_len = ov_len
        current.append(line)
        current_len += line_len

    if current:
        chunks.append("\n".join(current))
    return chunks


# ---------------------------------------------------------------------------
# Agent 1: Transcript Analyst
# ---------------------------------------------------------------------------

class TranscriptAnalystAgent:
    """Extracts structured requirements and senior-consultant clarifying questions."""

    def __init__(self, llm: LLMClient) -> None:
        self.llm = llm

    async def run(
        self,
        transcript: str,
        *,
        meeting_title: Optional[str] = None,
        client_name: Optional[str] = None,
        model_tier: Literal["primary", "fast"] = "primary",
    ) -> tuple[TranscriptAnalysis, list[LLMMetrics]]:
        chunks = chunk_transcript(transcript)
        all_reqs: list[RequirementItem] = []
        all_questions: list[ClarifyingQuestion] = []
        constraints: list[str] = []
        summaries: list[str] = []
        metrics_list: list[LLMMetrics] = []
        detected_title = meeting_title or "Client Discovery Call"
        detected_client = client_name or "Client"
        timeline = "Not specified"
        budget = "Not specified"

        for idx, chunk in enumerate(chunks, start=1):
            prompt = (
                f"Meeting Title Hint: {detected_title}\n"
                f"Client Name Hint: {detected_client}\n"
                f"Chunk {idx} of {len(chunks)}:\n\n{chunk}"
            )
            analysis, metrics = await self.llm.generate_structured(
                system_prompt=TRANSCRIPT_ANALYST_SYSTEM,
                user_prompt=prompt,
                response_schema=TranscriptAnalysis,
                model_tier=model_tier,
                mock_factory=lambda _m, c=chunk, t=detected_title, cl=detected_client: _mock_transcript_analysis(
                    c, t, cl
                ),
            )
            metrics_list.append(metrics)
            if idx == 1:
                detected_title = meeting_title or analysis.meeting_title
                detected_client = client_name or analysis.client_name
            if analysis.project_summary:
                summaries.append(analysis.project_summary)
            if analysis.timeline_expectations != "Not specified":
                timeline = analysis.timeline_expectations
            if analysis.budget_signals != "Not specified":
                budget = analysis.budget_signals
            all_reqs.extend(analysis.requirements)
            all_questions.extend(analysis.clarifying_questions)
            constraints.extend(analysis.constraints)

        # Deduplicate and re-number requirements & questions cleanly
        seen_titles: set[str] = set()
        dedup_reqs: list[RequirementItem] = []
        for req in all_reqs:
            key = req.title.strip().lower()
            if key not in seen_titles:
                seen_titles.add(key)
                req.id = f"REQ-{len(dedup_reqs) + 1}"
                dedup_reqs.append(req)

        seen_q: set[str] = set()
        dedup_qs: list[ClarifyingQuestion] = []
        for q in all_questions:
            key = q.question.strip().lower()
            if key not in seen_q:
                seen_q.add(key)
                q.id = f"Q-{len(dedup_qs) + 1}"
                dedup_qs.append(q)

        merged = TranscriptAnalysis(
            meeting_title=detected_title,
            client_name=detected_client,
            project_summary=" ".join(summaries).strip(),
            transcript_chunks_processed=len(chunks),
            requirements=dedup_reqs,
            clarifying_questions=dedup_qs,
            constraints=list(dict.fromkeys(constraints)),
            timeline_expectations=timeline,
            budget_signals=budget,
        )
        return merged, metrics_list


# ---------------------------------------------------------------------------
# Agent 2: Product-Fit Checker (calls Task 1 API)
# ---------------------------------------------------------------------------

class ProductFitCheckerAgent:
    """Checks each requirement against Task 1 Knowledge Brain (/api/v1/ask & /search)."""

    def __init__(self, llm: LLMClient, task1: Task1Client) -> None:
        self.llm = llm
        self.task1 = task1

    async def run(
        self,
        analysis: TranscriptAnalysis,
        *,
        model_tier: Literal["primary", "fast"] = "fast",
    ) -> tuple[ProductFitReport, list[LLMMetrics]]:
        warnings: list[str] = []
        task1_reachable = True
        try:
            await self.task1.health()
        except Exception as exc:  # noqa: BLE001
            task1_reachable = False
            warnings.append(f"Task 1 Knowledge Brain unreachable ({exc}); fit checks used fallback reasoning.")

        sem = asyncio.Semaphore(4)
        metrics_list: list[LLMMetrics] = []

        async def check_one(req: RequirementItem) -> tuple[ProductFitItem, LLMMetrics]:
            async with sem:
                ask_resp: dict = {}
                search_resp: dict = {}
                req_task1_ok = task1_reachable
                if task1_reachable:
                    question = (
                        f"Can Brilliant Directories handle this requirement with built-in settings or add-ons, "
                        f"or does it need custom code? Requirement: {req.title} — {req.description}"
                    )
                    try:
                        ask_resp, search_resp = await asyncio.gather(
                            self.task1.ask(question=question, context=req.quote, top_k=3),
                            self.task1.search(query=f"{req.title} {req.category}", top_k=3),
                        )
                    except Exception as exc:  # noqa: BLE001
                        req_task1_ok = False
                        warnings.append(f"Task 1 query failed for {req.id}: {exc}")

                sources = _extract_sources(ask_resp, search_resp)
                evidence_text = _format_task1_evidence(ask_resp, search_resp)
                prompt = (
                    f"Requirement ID: {req.id}\n"
                    f"Title: {req.title}\n"
                    f"Category: {req.category}\n"
                    f"Description: {req.description}\n\n"
                    f"Task 1 Knowledge Brain Evidence:\n{evidence_text}"
                )
                item, metrics = await self.llm.generate_structured(
                    system_prompt=PRODUCT_FIT_SYNTHESIS_SYSTEM,
                    user_prompt=prompt,
                    response_schema=ProductFitItem,
                    model_tier=model_tier,
                    mock_factory=lambda _m, r=req, srcs=sources, ok=req_task1_ok, ev=evidence_text: _mock_product_fit_item(
                        r, srcs, ok, ev
                    ),
                )
                item.requirement_id = req.id
                item.requirement_title = req.title
                item.task1_available = req_task1_ok
                if sources and not item.sources:
                    item.sources = sources
                return item, metrics

        results = await asyncio.gather(*(check_one(r) for r in analysis.requirements))
        items: list[ProductFitItem] = []
        for item, m in results:
            items.append(item)
            metrics_list.append(m)

        report = ProductFitReport(
            items=items,
            total_hours_saved=round(sum(i.estimated_hours_saved for i in items), 1),
            built_in_count=sum(1 for i in items if i.fit_type == "built_in_setting"),
            partial_config_count=sum(1 for i in items if i.fit_type == "partial_config"),
            custom_code_count=sum(1 for i in items if i.fit_type == "custom_code"),
            task1_reachable=task1_reachable,
            warnings=list(dict.fromkeys(warnings)),
        )
        return report, metrics_list


# ---------------------------------------------------------------------------
# Agent 3: Estimator & Scope Writer
# ---------------------------------------------------------------------------

class EstimatorScopeWriterAgent:
    """Produces SOW, developer task list with hours, and client-ready proposal."""

    def __init__(self, llm: LLMClient) -> None:
        self.llm = llm

    async def run(
        self,
        analysis: TranscriptAnalysis,
        product_fit: ProductFitReport,
        *,
        hourly_rate_usd: float = 125.0,
        model_tier: Literal["primary", "fast"] = "primary",
    ) -> tuple[SOWPackage, LLMMetrics]:
        prompt = (
            f"Hourly Rate USD: {hourly_rate_usd}\n\n"
            f"Transcript Analysis JSON:\n{analysis.model_dump_json(indent=2)}\n\n"
            f"Product-Fit Report JSON:\n{product_fit.model_dump_json(indent=2)}"
        )
        sow, metrics = await self.llm.generate_structured(
            system_prompt=ESTIMATOR_SCOPE_WRITER_SYSTEM,
            user_prompt=prompt,
            response_schema=SOWPackage,
            model_tier=model_tier,
            mock_factory=lambda _m: _mock_sow_package(analysis, product_fit, hourly_rate_usd),
        )
        # Enforce deterministic math & authoritative clarifying questions
        sow.hourly_rate_usd = hourly_rate_usd
        sow.total_hours = round(sum(t.estimated_hours for t in sow.developer_tasks), 1)
        sow.estimated_cost_usd = round(sow.total_hours * hourly_rate_usd, 2)
        if not sow.clarifying_questions:
            sow.clarifying_questions = analysis.clarifying_questions
        return sow, metrics


# ---------------------------------------------------------------------------
# Agent 4: Change-Order / Diff Agent
# ---------------------------------------------------------------------------

class ChangeOrderDiffAgent:
    """Compares a follow-up meeting transcript against a prior SOW."""

    def __init__(self, llm: LLMClient) -> None:
        self.llm = llm

    async def run(
        self,
        base_sow: SOWPackage,
        followup_transcript: str,
        *,
        followup_meeting_title: Optional[str] = None,
        model_tier: Literal["primary", "fast"] = "primary",
    ) -> tuple[ChangeOrderReport, LLMMetrics]:
        title = followup_meeting_title or "Follow-Up Scope Review"
        prompt = (
            f"Follow-Up Meeting Title: {title}\n"
            f"Base SOW Version: {base_sow.version}\n"
            f"Hourly Rate USD: {base_sow.hourly_rate_usd}\n\n"
            f"Base SOW JSON:\n{base_sow.model_dump_json(indent=2)}\n\n"
            f"Follow-Up Meeting Transcript:\n{followup_transcript}"
        )
        report, metrics = await self.llm.generate_structured(
            system_prompt=CHANGE_ORDER_DIFF_SYSTEM,
            user_prompt=prompt,
            response_schema=ChangeOrderReport,
            model_tier=model_tier,
            mock_factory=lambda _m: _mock_change_order(base_sow, followup_transcript, title),
        )
        report.id = f"co_{uuid.uuid4().hex[:8]}"
        report.base_sow_version = base_sow.version
        report.followup_meeting_title = title
        report.status = "pending_review"

        # Enforce deterministic delta math
        net_delta = round(sum(item.impact_hours for item in report.items), 1)
        report.net_hours_delta = net_delta
        extra_quote = round(
            sum(
                item.extra_cost_usd if item.extra_cost_usd > 0 else max(0.0, item.impact_hours) * base_sow.hourly_rate_usd
                for item in report.items
                if item.change_type in ("out_of_scope_extra", "modified") and item.impact_hours > 0
            ),
            2,
        )
        report.extra_quote_usd = extra_quote
        report.updated_total_hours = round(base_sow.total_hours + net_delta, 1)
        report.updated_total_cost_usd = round(base_sow.estimated_cost_usd + extra_quote, 2)
        return report, metrics


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------

class MeetingSOWPipeline:
    """Coordinates all 4 agents for initial SOW generation and follow-up Change Orders."""

    def __init__(
        self,
        settings: Settings | None = None,
        task1_client: Task1Client | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.llm = LLMClient(self.settings)
        self.task1 = task1_client or Task1Client(self.settings)
        self.analyst = TranscriptAnalystAgent(self.llm)
        self.fit_checker = ProductFitCheckerAgent(self.llm, self.task1)
        self.estimator = EstimatorScopeWriterAgent(self.llm)
        self.diff_agent = ChangeOrderDiffAgent(self.llm)

    async def generate_sow(
        self,
        *,
        transcript: str,
        meeting_title: Optional[str] = None,
        client_name: Optional[str] = None,
        model_tier: Literal["primary", "fast"] = "primary",
        hourly_rate_usd: Optional[float] = None,
    ) -> tuple[TranscriptAnalysis, ProductFitReport, SOWPackage, list[LLMMetrics]]:
        rate = hourly_rate_usd or self.settings.hourly_rate_usd
        analysis, m1 = await self.analyst.run(
            transcript,
            meeting_title=meeting_title,
            client_name=client_name,
            model_tier=model_tier,
        )
        fit_tier: Literal["primary", "fast"] = "fast" if model_tier == "primary" else "fast"
        product_fit, m2 = await self.fit_checker.run(analysis, model_tier=fit_tier)
        sow, m3 = await self.estimator.run(
            analysis,
            product_fit,
            hourly_rate_usd=rate,
            model_tier=model_tier,
        )
        return analysis, product_fit, sow, [*m1, *m2, m3]

    async def generate_change_order(
        self,
        *,
        base_sow: SOWPackage,
        followup_transcript: str,
        followup_meeting_title: Optional[str] = None,
        model_tier: Literal["primary", "fast"] = "primary",
    ) -> tuple[ChangeOrderReport, LLMMetrics]:
        return await self.diff_agent.run(
            base_sow,
            followup_transcript,
            followup_meeting_title=followup_meeting_title,
            model_tier=model_tier,
        )


# ---------------------------------------------------------------------------
# Task 1 Evidence Helpers & Deterministic Mock Factories (MOCK_LLM=true)
# ---------------------------------------------------------------------------

def _extract_sources(ask_resp: dict, search_resp: dict) -> list[Task1SourceRef]:
    sources: list[Task1SourceRef] = []
    seen: set[str] = set()
    for src in ask_resp.get("sources", []) or []:
        title = src.get("title", "")
        if title and title not in seen:
            seen.add(title)
            sources.append(
                Task1SourceRef(
                    title=title,
                    url=src.get("url", ""),
                    category=src.get("category", ""),
                    snippet=src.get("snippet", ""),
                    image_notes=src.get("image_notes", []) or [],
                )
            )
    for res in search_resp.get("results", []) or []:
        title = res.get("title", "")
        if title and title not in seen:
            seen.add(title)
            sources.append(
                Task1SourceRef(
                    title=title,
                    url=res.get("url", ""),
                    category=res.get("category", ""),
                    snippet=(res.get("content", "") or "")[:240],
                    image_notes=res.get("image_descriptions", []) or [],
                )
            )
    return sources[:4]


def _format_task1_evidence(ask_resp: dict, search_resp: dict) -> str:
    if not ask_resp and not search_resp:
        return "No Task 1 evidence available."
    parts: list[str] = []
    if ask_resp:
        parts.append(
            f"ASK confident={ask_resp.get('confident')}: {ask_resp.get('answer', '')}"
        )
    for res in (search_resp.get("results") or [])[:3]:
        parts.append(
            f"SEARCH [{res.get('title')}] (score={res.get('score')}): {(res.get('content') or '')[:300]}"
        )
    return "\n".join(parts)


def _mock_transcript_analysis(
    transcript: str,
    meeting_title: str,
    client_name: str,
) -> TranscriptAnalysis:
    lower = transcript.lower()
    reqs: list[RequirementItem] = []

    if "stripe" in lower or "recurring" in lower or "membership" in lower or "billing" in lower:
        reqs.append(
            RequirementItem(
                id="REQ-1",
                title="Recurring Membership Billing via Stripe",
                description="Support monthly and annual membership tiers with automated Stripe recurring payments.",
                priority="must_have",
                category="Payments",
                speaker="Client",
                quote="Monthly and annual membership tiers with Stripe recurring billing.",
            )
        )
    if "radius" in lower or "location" in lower or "zip" in lower or "search" in lower:
        reqs.append(
            RequirementItem(
                id=f"REQ-{len(reqs) + 1}",
                title="Location & Radius Search Filter",
                description="Allow visitors to search directory listings by city/ZIP code with configurable mile radius.",
                priority="must_have",
                category="Search",
                speaker="Client",
                quote="Users should search providers within 25 miles of their ZIP code.",
            )
        )
    if "crm" in lower or "hubspot" in lower or "salesforce" in lower or "webhook" in lower or "sync" in lower:
        reqs.append(
            RequirementItem(
                id=f"REQ-{len(reqs) + 1}",
                title="External CRM Two-Way Sync",
                description="Custom integration syncing new member signups and lead inquiries with external CRM.",
                priority="should_have",
                category="Integrations",
                speaker="Client",
                quote="Sync member signups and leads to our CRM in real time.",
            )
        )
    if "import" in lower or "csv" in lower or "migrat" in lower:
        reqs.append(
            RequirementItem(
                id=f"REQ-{len(reqs) + 1}",
                title="Legacy Member CSV Data Migration",
                description="Import existing member directory records and map custom fields cleanly.",
                priority="must_have",
                category="Data Migration",
                speaker="Client",
                quote="Import our existing spreadsheet of member listings.",
            )
        )
    if not reqs:
        reqs.append(
            RequirementItem(
                id="REQ-1",
                title="Core Directory Configuration & Launch",
                description="Configure member plans, search filters, and branded landing pages.",
                priority="must_have",
                category="Core Setup",
                speaker="Client",
                quote=transcript[:120],
            )
        )

    questions = [
        ClarifyingQuestion(
            id="Q-1",
            question="Do existing members have active Stripe subscriptions that must be migrated without re-entering cards?",
            why_it_matters="Impacts billing migration complexity and potential Stripe customer ID mapping.",
            target_stakeholder="Client Finance / Ops",
            related_requirement_id="REQ-1",
        ),
        ClarifyingQuestion(
            id="Q-2",
            question="Which custom fields in the legacy dataset must be searchable vs. display-only?",
            why_it_matters="Determines whether built-in search widgets suffice or custom indexes are needed.",
            target_stakeholder="Product Owner",
            related_requirement_id=reqs[-1].id,
        ),
    ]

    return TranscriptAnalysis(
        meeting_title=meeting_title,
        client_name=client_name,
        project_summary=f"Discovery summary for {client_name}: {len(reqs)} core requirements identified.",
        transcript_chunks_processed=1,
        requirements=reqs,
        clarifying_questions=questions,
        constraints=["Zero downtime during launch window"],
        timeline_expectations="4–6 weeks",
        budget_signals="Prefers built-in configuration over custom dev where possible",
    )


def _mock_product_fit_item(
    req: RequirementItem,
    sources: list[Task1SourceRef],
    task1_ok: bool,
    evidence: str,
) -> ProductFitItem:
    text = f"{req.title} {req.description} {evidence}".lower()
    if any(k in text for k in ("stripe", "recurring", "radius", "search", "csv", "import")):
        return ProductFitItem(
            requirement_id=req.id,
            requirement_title=req.title,
            fit_type="built_in_setting",
            confidence=0.92,
            recommended_approach="Configure native Brilliant Directories admin settings instead of writing custom code.",
            bd_settings_path="Admin > Finance / Search Settings",
            estimated_hours_saved=14.0,
            sources=sources,
            task1_available=task1_ok,
        )
    return ProductFitItem(
        requirement_id=req.id,
        requirement_title=req.title,
        fit_type="custom_code",
        confidence=0.84,
        recommended_approach="Implement custom webhook/API connector with retry queue and field mapping.",
        bd_settings_path="Developer > Webhooks & API",
        estimated_hours_saved=0.0,
        sources=sources,
        task1_available=task1_ok,
    )


def _mock_sow_package(
    analysis: TranscriptAnalysis,
    product_fit: ProductFitReport,
    hourly_rate_usd: float,
) -> SOWPackage:
    tasks: list[DeveloperTask] = []
    deliverables: list[SOWDeliverable] = []

    for idx, item in enumerate(product_fit.items, start=1):
        is_builtin = item.fit_type == "built_in_setting"
        hours = 3.0 if is_builtin else (6.0 if item.fit_type == "partial_config" else 16.0)
        work_type: Literal["configuration", "custom_dev", "qa_testing", "deployment"] = (
            "configuration" if is_builtin else "custom_dev"
        )
        tasks.append(
            DeveloperTask(
                id=f"TASK-{idx}",
                title=f"{'Configure' if is_builtin else 'Build'}: {item.requirement_title}",
                description=item.recommended_approach,
                work_type=work_type,
                estimated_hours=hours,
                role="BD Solutions Specialist" if is_builtin else "Full-Stack Developer",
                related_requirement_id=item.requirement_id,
            )
        )
        deliverables.append(
            SOWDeliverable(
                title=item.requirement_title,
                description=item.recommended_approach,
                acceptance_criteria=[
                    f"{item.requirement_title} verified in staging environment",
                    "Client sign-off on acceptance checklist",
                ],
            )
        )

    tasks.append(
        DeveloperTask(
            id=f"TASK-{len(tasks) + 1}",
            title="End-to-End QA, UAT & Production Launch",
            description="Cross-browser QA, payment sandbox verification, and DNS/SSL launch checklist.",
            work_type="qa_testing",
            estimated_hours=4.0,
            role="QA Engineer",
        )
    )

    total_hours = round(sum(t.estimated_hours for t in tasks), 1)
    total_cost = round(total_hours * hourly_rate_usd, 2)
    proposal_md = (
        f"# Proposal & Scope of Work: {analysis.meeting_title}\n\n"
        f"**Prepared for:** {analysis.client_name}\n\n"
        f"## Executive Summary\n{analysis.project_summary}\n\n"
        f"**Product-Fit Savings:** By leveraging Brilliant Directories built-in settings "
        f"({product_fit.built_in_count} requirements), we saved an estimated **{product_fit.total_hours_saved} hours** "
        f"of custom engineering.\n\n"
        f"## Investment & Timeline\n"
        f"- **Total Estimated Hours:** {total_hours} hrs\n"
        f"- **Rate:** ${hourly_rate_usd:,.2f}/hr\n"
        f"- **Estimated Investment:** ${total_cost:,.2f}\n"
    )

    return SOWPackage(
        version=1,
        project_title=analysis.meeting_title,
        client_name=analysis.client_name,
        executive_summary=analysis.project_summary,
        in_scope_deliverables=deliverables,
        out_of_scope=[
            "Native iOS/Android mobile applications",
            "Custom copywriting or stock photography licensing",
        ],
        assumptions=[
            "Client provides Stripe API keys and brand assets within 5 business days",
            "All work subject to human approval before client delivery",
        ],
        developer_tasks=tasks,
        total_hours=total_hours,
        hourly_rate_usd=hourly_rate_usd,
        estimated_cost_usd=total_cost,
        estimated_timeline_weeks=max(1.0, round(total_hours / 20.0, 1)),
        client_proposal_markdown=proposal_md,
        clarifying_questions=analysis.clarifying_questions,
    )


def _mock_change_order(
    base_sow: SOWPackage,
    followup_transcript: str,
    title: str,
) -> ChangeOrderReport:
    lower = followup_transcript.lower()
    items: list[ScopeDiffItem] = []

    if base_sow.in_scope_deliverables:
        items.append(
            ScopeDiffItem(
                change_type="unchanged",
                title=base_sow.in_scope_deliverables[0].title,
                description="Confirmed unchanged from original SOW.",
                impact_hours=0.0,
                extra_cost_usd=0.0,
                rationale="Matches approved baseline deliverable.",
            )
        )

    if "sso" in lower or "okta" in lower or "saml" in lower or "mobile" in lower or "app" in lower or "zapier" in lower or "multi-currency" in lower:
        items.append(
            ScopeDiffItem(
                change_type="out_of_scope_extra",
                title="Newly Requested Integration / Enterprise Auth",
                description="Follow-up introduced net-new integration/authentication outside original SOW.",
                impact_hours=18.0,
                extra_cost_usd=round(18.0 * base_sow.hourly_rate_usd, 2),
                rationale="Not included in v1 baseline deliverables; requires Change Order approval.",
            )
        )
    else:
        items.append(
            ScopeDiffItem(
                change_type="modified",
                title="Refined Search / Filter Configuration",
                description="Adjusted filter defaults per follow-up feedback.",
                impact_hours=4.0,
                extra_cost_usd=round(4.0 * base_sow.hourly_rate_usd, 2),
                rationale="Minor scope adjustment from follow-up call.",
            )
        )

    net_delta = round(sum(i.impact_hours for i in items), 1)
    extra_quote = round(sum(i.extra_cost_usd for i in items), 2)
    md = (
        f"# Change Order — {title}\n\n"
        f"Comparing follow-up requests against SOW v{base_sow.version}.\n"
        f"- **Net Hours Delta:** +{net_delta} hrs\n"
        f"- **Additional Quote:** ${extra_quote:,.2f}\n"
    )
    return ChangeOrderReport(
        base_sow_version=base_sow.version,
        followup_meeting_title=title,
        summary=f"Follow-up review identified {len(items)} scope comparison items.",
        items=items,
        net_hours_delta=net_delta,
        extra_quote_usd=extra_quote,
        updated_total_hours=round(base_sow.total_hours + net_delta, 1),
        updated_total_cost_usd=round(base_sow.estimated_cost_usd + extra_quote, 2),
        client_change_order_markdown=md,
        status="pending_review",
    )
