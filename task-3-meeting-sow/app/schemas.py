"""Typed Pydantic schemas for all Task 3 agent handoffs, APIs, and approval gates."""

from typing import Literal, Optional
from pydantic import BaseModel, Field


class RequirementItem(BaseModel):
    """Single extracted client requirement from a discovery/follow-up transcript."""

    id: str = Field(description="Short requirement ID, e.g. REQ-1")
    title: str = Field(description="Concise requirement title")
    description: str = Field(description="Detailed requirement description")
    priority: Literal["must_have", "should_have", "nice_to_have"] = "must_have"
    category: str = Field(default="general", description="Domain area, e.g. Payments, Search, Membership")
    speaker: str = Field(default="Client", description="Speaker who raised the requirement")
    quote: str = Field(default="", description="Short verbatim or near-verbatim supporting quote")


class ClarifyingQuestion(BaseModel):
    """Senior-consultant clarifying question for ambiguities or hidden risks."""

    id: str = Field(description="Question ID, e.g. Q-1")
    question: str = Field(description="Clear question for the client")
    why_it_matters: str = Field(description="Impact on scope, timeline, or architecture")
    target_stakeholder: str = Field(default="Client Lead")
    related_requirement_id: Optional[str] = None


class TranscriptAnalysis(BaseModel):
    """Output of Agent 1: Transcript Analyst."""

    meeting_title: str
    client_name: str
    project_summary: str
    transcript_chunks_processed: int = 1
    requirements: list[RequirementItem] = Field(default_factory=list)
    clarifying_questions: list[ClarifyingQuestion] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)
    timeline_expectations: str = "Not specified"
    budget_signals: str = "Not specified"


class Task1SourceRef(BaseModel):
    """Knowledge Brain citation returned from Task 1."""

    title: str
    url: str = ""
    category: str = ""
    snippet: str = ""
    image_notes: list[str] = Field(default_factory=list)


class ProductFitItem(BaseModel):
    """Product-fit assessment for a single requirement against Task 1 Knowledge Brain."""

    requirement_id: str
    requirement_title: str
    fit_type: Literal["built_in_setting", "partial_config", "custom_code", "unknown"]
    confidence: float = Field(ge=0.0, le=1.0)
    recommended_approach: str
    bd_settings_path: str = ""
    estimated_hours_saved: float = Field(ge=0.0, default=0.0)
    sources: list[Task1SourceRef] = Field(default_factory=list)
    task1_available: bool = True


class ProductFitReport(BaseModel):
    """Output of Agent 2: Product-Fit Checker."""

    items: list[ProductFitItem] = Field(default_factory=list)
    total_hours_saved: float = 0.0
    built_in_count: int = 0
    partial_config_count: int = 0
    custom_code_count: int = 0
    task1_reachable: bool = True
    warnings: list[str] = Field(default_factory=list)


class DeveloperTask(BaseModel):
    """Actionable engineering or configuration task with hour estimate."""

    id: str = Field(description="Task ID, e.g. TASK-1")
    title: str
    description: str
    work_type: Literal["configuration", "custom_dev", "qa_testing", "deployment"]
    estimated_hours: float = Field(gt=0.0)
    role: str = Field(default="Full-Stack Developer")
    dependencies: list[str] = Field(default_factory=list)
    related_requirement_id: Optional[str] = None


class SOWDeliverable(BaseModel):
    """Client-facing deliverable in the Scope of Work."""

    title: str
    description: str
    acceptance_criteria: list[str] = Field(default_factory=list)


class SOWPackage(BaseModel):
    """Output of Agent 3: Estimator & Scope Writer."""

    version: int = 1
    project_title: str
    client_name: str
    executive_summary: str
    in_scope_deliverables: list[SOWDeliverable] = Field(default_factory=list)
    out_of_scope: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    developer_tasks: list[DeveloperTask] = Field(default_factory=list)
    total_hours: float = 0.0
    hourly_rate_usd: float = 125.0
    estimated_cost_usd: float = 0.0
    estimated_timeline_weeks: float = 1.0
    client_proposal_markdown: str
    clarifying_questions: list[ClarifyingQuestion] = Field(default_factory=list)


class ScopeDiffItem(BaseModel):
    """Single item in a follow-up Change Order / Scope Diff."""

    change_type: Literal["unchanged", "modified", "new_in_scope", "out_of_scope_extra", "removed"]
    title: str
    description: str
    impact_hours: float = 0.0
    extra_cost_usd: float = 0.0
    rationale: str = ""


class ChangeOrderReport(BaseModel):
    """Output of Agent 4: Change-Order / Diff Agent."""

    id: str = ""
    base_sow_version: int = 1
    followup_meeting_title: str
    summary: str
    items: list[ScopeDiffItem] = Field(default_factory=list)
    net_hours_delta: float = 0.0
    extra_quote_usd: float = 0.0
    updated_total_hours: float = 0.0
    updated_total_cost_usd: float = 0.0
    client_change_order_markdown: str
    status: Literal["pending_review", "approved", "rejected", "changes_requested"] = "pending_review"
    reviewer_name: Optional[str] = None
    review_notes: Optional[str] = None
    reviewed_at: Optional[str] = None


class LLMMetrics(BaseModel):
    """Aggregated LLM usage metrics for a pipeline run."""

    provider: str
    model_used: str
    prompt_version: str
    input_tokens: int = 0
    output_tokens: int = 0
    estimated_cost_usd: float = 0.0
    latency_ms: int = 0


ApprovalStatus = Literal["pending_review", "approved", "rejected", "changes_requested"]


class ProjectRecord(BaseModel):
    """Persisted Meeting-to-SOW project with human approval gate state."""

    id: str
    client_name: str
    project_title: str
    status: ApprovalStatus = "pending_review"
    reviewer_name: Optional[str] = None
    review_notes: Optional[str] = None
    reviewed_at: Optional[str] = None
    created_at: str
    updated_at: str
    transcript_text: str
    analysis: TranscriptAnalysis
    product_fit: ProductFitReport
    sow: SOWPackage
    change_orders: list[ChangeOrderReport] = Field(default_factory=list)
    llm_metrics: list[LLMMetrics] = Field(default_factory=list)


# --- API Request / Response Models ---

class AnalyzeMeetingRequest(BaseModel):
    """Request to run the Meeting -> SOW pipeline on a transcript."""

    transcript: str = Field(min_length=20)
    meeting_title: Optional[str] = None
    client_name: Optional[str] = None
    model_tier: Literal["primary", "fast"] = "primary"
    hourly_rate_usd: Optional[float] = Field(default=None, gt=0)


class FollowUpChangeOrderRequest(BaseModel):
    """Request to compare a follow-up meeting transcript against an existing SOW."""

    followup_transcript: str = Field(min_length=20)
    followup_meeting_title: Optional[str] = None
    model_tier: Literal["primary", "fast"] = "primary"


class ReviewDecisionRequest(BaseModel):
    """Human-in-the-loop approval gate decision."""

    decision: Literal["approved", "rejected", "changes_requested"]
    reviewer_name: str = Field(min_length=1, default="Founder / Lead Consultant")
    notes: str = ""
