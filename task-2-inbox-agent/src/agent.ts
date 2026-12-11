import type { AppConfig } from "./config.js";
import type { InboxDatabase } from "./db.js";
import type { LlmClient } from "./llm.js";
import {
  BASE_CLASSIFY_PROMPT_V1,
  BASE_LEARN_PROMPT_V1,
  buildDraftSystemPrompt,
} from "./prompts.js";
import {
  ClassificationResultSchema,
  DraftOutputSchema,
  ExtractedLearningSchema,
  type CategoryGate,
  type EmailRecord,
  type HumanActionRequest,
  type LearningVersion,
  type Task1Source,
} from "./schemas.js";
import type { Task1Client } from "./task1Client.js";

export interface ProcessEmailResult {
  email: EmailRecord;
  gate: CategoryGate;
  autoSent: boolean;
}

export interface HumanActionResult {
  email: EmailRecord;
  gate: CategoryGate;
  learnedVersion: LearningVersion | null;
}

export class InboxAgent {
  constructor(
    private readonly config: AppConfig,
    private readonly db: InboxDatabase,
    private readonly task1: Task1Client,
    private readonly llm: LlmClient
  ) {}

  async processEmail(
    emailId: string,
    options?: { classifyModel?: string; draftModel?: string; bypassCache?: boolean }
  ): Promise<ProcessEmailResult> {
    const email = this.db.getEmail(emailId);
    if (!email) {
      throw new Error(`Email ${emailId} not found`);
    }

    // 1. Classify email (fast model tier by default)
    const classifyPrompt = `From: ${email.from_name} <${email.from_email}>
Subject: ${email.subject}
Body:
${email.body}`;

    const classifyRes = await this.llm.generateStructured({
      task: "classify",
      model: options?.classifyModel,
      systemPrompt: BASE_CLASSIFY_PROMPT_V1,
      userPrompt: classifyPrompt,
      schema: ClassificationResultSchema,
      bypassCache: options?.bypassCache,
    });

    const classification = classifyRes.data;
    let totalCost = classifyRes.costUsd;
    let totalLatency = classifyRes.latencyMs;

    // 2. Query Task 1 Knowledge Brain over HTTP
    const question =
      classification.product_question ??
      `${email.subject}: ${email.body.slice(0, 300)}`;

    let knowledgeContext = "No Task 1 query needed.";
    let sources: Task1Source[] = [];
    let task1Confident: boolean | null = null;
    let escalationTicketId: string | null = null;

    const shouldQueryTask1 =
      classification.category === "how_to" ||
      classification.category === "new_project" ||
      classification.category === "quote" ||
      classification.product_question !== null;

    if (shouldQueryTask1) {
      const askStart = Date.now();
      const askRes = await this.task1.ask({
        question,
        context: `Email category: ${classification.category}. Customer: ${email.from_name}.`,
        top_k: 5,
      });
      totalLatency += Date.now() - askStart;
      sources = askRes.sources;
      task1Confident = askRes.confident;
      escalationTicketId = askRes.escalation_ticket_id ?? null;

      // Also run /api/v1/search for supporting snippets when confident
      let searchBlock = "";
      if (askRes.confident) {
        const searchRes = await this.task1.search({
          query: question.slice(0, 120),
          top_k: 3,
        });
        if (searchRes.results.length > 0) {
          searchBlock =
            "\nAdditional Search Results:\n" +
            searchRes.results
              .map((r) => `- ${r.title} (${r.url}): ${r.content.slice(0, 180)}`)
              .join("\n");
        }
      }

      const sourceLines = askRes.sources
        .map(
          (s) =>
            `- ${s.title} (${s.url}): ${s.snippet}${
              s.image_notes.length > 0
                ? ` [Visual notes: ${s.image_notes.join("; ")}]`
                : ""
            }`
        )
        .join("\n");

      knowledgeContext = `Task 1 Answer (confident=${askRes.confident}, escalation_ticket_id: ${
        escalationTicketId ?? "none"
      }):
${askRes.answer}

Sources:
${sourceLines || "None"}${searchBlock}`;
    }

    // 3. Draft reply using active versioned learning rules
    const activeRules = this.db.getActiveLearningRules(classification.category);
    const promptVersion = this.db.getCurrentPromptVersion();
    const draftSystemPrompt = buildDraftSystemPrompt(activeRules);

    const draftUserPrompt = `Customer Email:
From: ${email.from_name} <${email.from_email}>
Subject: ${email.subject}
Category: ${classification.category} (urgency: ${classification.urgency})
Body:
${email.body}

Knowledge Brain Context:
${knowledgeContext}`;

    const draftRes = await this.llm.generateStructured({
      task: "draft",
      model: options?.draftModel,
      systemPrompt: draftSystemPrompt,
      userPrompt: draftUserPrompt,
      schema: DraftOutputSchema,
      bypassCache: options?.bypassCache,
    });

    totalCost = Number((totalCost + draftRes.costUsd).toFixed(6));
    totalLatency += draftRes.latencyMs;

    const draft = draftRes.data;
    const needsFollowUp =
      classification.needs_follow_up ||
      draft.needs_follow_up ||
      task1Confident === false;
    const followUpReason =
      draft.follow_up_reason ??
      classification.follow_up_reason ??
      (task1Confident === false
        ? `Awaiting Task 1 escalation ${escalationTicketId ?? ""}`.trim()
        : null);

    // 4. Check 20-in-a-row Auto-Send Gate
    let gate = this.db.getGate(classification.category);
    const canAutoSend =
      gate.auto_send_enabled &&
      draft.confidence >= 0.8 &&
      task1Confident !== false &&
      classification.category !== "complaint" &&
      classification.category !== "refund";

    const status = canAutoSend ? "auto_sent" : "pending_review";
    if (canAutoSend) {
      gate = this.db.recordGateOutcome(
        classification.category,
        "auto_sent",
        this.config.autoSendThreshold
      );
    }

    const updated = this.db.updateProcessedEmail(email.id, {
      status,
      category: classification.category,
      urgency: classification.urgency,
      classification_confidence: classification.confidence,
      summary: classification.summary,
      draft_subject: draft.subject,
      draft_body: draft.body,
      final_subject: canAutoSend ? draft.subject : null,
      final_body: canAutoSend ? draft.body : null,
      draft_confidence: draft.confidence,
      sources,
      task1_confident: task1Confident,
      escalation_ticket_id: escalationTicketId,
      needs_follow_up: needsFollowUp,
      follow_up_reason: followUpReason,
      prompt_version: promptVersion,
      model_used: draftRes.modelUsed,
      cost_usd: totalCost,
      latency_ms: totalLatency,
    });

    return { email: updated, gate, autoSent: canAutoSend };
  }

  async applyHumanAction(
    emailId: string,
    req: HumanActionRequest
  ): Promise<HumanActionResult> {
    const email = this.db.getEmail(emailId);
    if (!email) {
      throw new Error(`Email ${emailId} not found`);
    }
    if (!email.category || !email.draft_body || !email.draft_subject) {
      throw new Error(`Email ${emailId} has not been processed yet`);
    }

    const finalSubject = req.final_subject ?? email.draft_subject;
    const finalBody = req.final_body ?? email.draft_body;

    if (
      (req.action === "edit" || req.action === "rewrite") &&
      finalBody.trim() === email.draft_body.trim() &&
      finalSubject.trim() === email.draft_subject.trim()
    ) {
      throw new Error(
        `Action '${req.action}' requires changes to subject or body`
      );
    }

    const statusMap = {
      send_unchanged: "sent_unchanged",
      edit: "edited",
      rewrite: "rewritten",
    } as const;

    const updatedEmail = this.db.recordHumanAction(
      email.id,
      statusMap[req.action],
      finalSubject,
      finalBody
    );

    const gate = this.db.recordGateOutcome(
      email.category,
      req.action,
      this.config.autoSendThreshold
    );

    let learnedVersion: LearningVersion | null = null;
    if (req.action === "edit" || req.action === "rewrite") {
      const learnPrompt = `Category: ${email.category}
Customer Subject: ${email.subject}
Customer Body: ${email.body.slice(0, 400)}

Original AI Draft Subject: ${email.draft_subject}
Original AI Draft Body:
${email.draft_body}

Human Final Subject: ${finalSubject}
Human Final Body:
${finalBody}
${req.feedback_note ? `\nHuman Note: ${req.feedback_note}` : ""}`;

      const learnRes = await this.llm.generateStructured({
        task: "learn",
        systemPrompt: BASE_LEARN_PROMPT_V1,
        userPrompt: learnPrompt,
        schema: ExtractedLearningSchema,
        bypassCache: true,
      });

      learnedVersion = this.db.addLearningVersion({
        category: learnRes.data.applies_to_category ?? email.category,
        rule_text: learnRes.data.rule_text,
        edit_summary: learnRes.data.edit_summary,
        source_email_id: email.id,
      });
    }

    return {
      email: updatedEmail,
      gate,
      learnedVersion,
    };
  }
}
