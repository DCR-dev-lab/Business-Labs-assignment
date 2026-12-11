import { z } from "zod";

export const EMAIL_CATEGORIES = [
  "how_to",
  "new_project",
  "refund",
  "complaint",
  "quote",
  "follow_up",
] as const;

export const EmailCategorySchema = z.enum(EMAIL_CATEGORIES);
export type EmailCategory = z.infer<typeof EmailCategorySchema>;

export const IncomingEmailInputSchema = z.object({
  id: z.string().min(1).optional(),
  from_name: z.string().min(1),
  from_email: z.string().email(),
  subject: z.string().min(1),
  body: z.string().min(1),
  received_at: z.string().optional(),
});
export type IncomingEmailInput = z.infer<typeof IncomingEmailInputSchema>;

export const ClassificationResultSchema = z.object({
  category: EmailCategorySchema,
  confidence: z.number().min(0).max(1),
  summary: z.string().min(1),
  product_question: z.string().nullable(),
  needs_follow_up: z.boolean(),
  follow_up_reason: z.string().nullable(),
  urgency: z.enum(["low", "medium", "high"]),
});
export type ClassificationResult = z.infer<typeof ClassificationResultSchema>;

// --- Task 1 Contracts (from CONTRACTS.md) ---

export const Task1HealthSchema = z.object({
  status: z.string(),
  articles_indexed: z.number().nullable().optional(),
  images_indexed: z.number().nullable().optional(),
  last_sync: z.string().nullable().optional(),
});
export type Task1Health = z.infer<typeof Task1HealthSchema>;

export const Task1SourceSchema = z.object({
  title: z.string(),
  url: z.string(),
  category: z.string().nullable().optional().transform((v) => v ?? ""),
  folder: z.string().nullable().optional().transform((v) => v ?? ""),
  snippet: z.string().nullable().optional().transform((v) => v ?? ""),
  image_notes: z.array(z.string()).nullable().optional().transform((v) => v ?? []),
});
export type Task1Source = z.infer<typeof Task1SourceSchema>;

export const Task1AskResponseSchema = z.object({
  answer: z.string(),
  confident: z.boolean(),
  sources: z.array(Task1SourceSchema).nullable().optional().transform((v) => v ?? []),
  escalation_ticket_id: z.string().nullable().optional().transform((v) => v ?? null),
  model_used: z.string().nullable().optional(),
  cost_usd: z.number().nullable().optional(),
  latency_ms: z.number().nullable().optional(),
});
export type Task1AskResponse = z.infer<typeof Task1AskResponseSchema>;

export const Task1SearchResultSchema = z.object({
  title: z.string(),
  url: z.string(),
  category: z.string().nullable().optional().transform((v) => v ?? ""),
  folder: z.string().nullable().optional().transform((v) => v ?? ""),
  content: z.string().nullable().optional().transform((v) => v ?? ""),
  image_descriptions: z.array(z.string()).nullable().optional().transform((v) => v ?? []),
  score: z.number().nullable().optional().transform((v) => v ?? 0),
});

export const Task1SearchResponseSchema = z.object({
  results: z.array(Task1SearchResultSchema).default([]),
});
export type Task1SearchResponse = z.infer<typeof Task1SearchResponseSchema>;

// --- Drafting & Learning ---

export const DraftOutputSchema = z.object({
  subject: z.string().min(1),
  body: z.string().min(1),
  confidence: z.number().min(0).max(1),
  needs_follow_up: z.boolean(),
  follow_up_reason: z.string().nullable(),
});
export type DraftOutput = z.infer<typeof DraftOutputSchema>;

export const HumanActionTypeSchema = z.enum([
  "send_unchanged",
  "edit",
  "rewrite",
]);
export type HumanActionType = z.infer<typeof HumanActionTypeSchema>;

export const HumanActionRequestSchema = z.object({
  action: HumanActionTypeSchema,
  final_subject: z.string().min(1).optional(),
  final_body: z.string().min(1).optional(),
  feedback_note: z.string().optional(),
});
export type HumanActionRequest = z.infer<typeof HumanActionRequestSchema>;

export const ExtractedLearningSchema = z.object({
  rule_text: z.string().min(5),
  edit_summary: z.string().min(3),
  applies_to_category: EmailCategorySchema.nullable(),
});
export type ExtractedLearning = z.infer<typeof ExtractedLearningSchema>;

export const EmailStatusSchema = z.enum([
  "new",
  "pending_review",
  "sent_unchanged",
  "edited",
  "rewritten",
  "auto_sent",
]);
export type EmailStatus = z.infer<typeof EmailStatusSchema>;

export interface EmailRecord {
  id: string;
  from_name: string;
  from_email: string;
  subject: string;
  body: string;
  received_at: string;
  status: EmailStatus;
  category: EmailCategory | null;
  urgency: "low" | "medium" | "high" | null;
  classification_confidence: number | null;
  summary: string | null;
  draft_subject: string | null;
  draft_body: string | null;
  final_subject: string | null;
  final_body: string | null;
  draft_confidence: number | null;
  sources: Task1Source[];
  task1_confident: boolean | null;
  escalation_ticket_id: string | null;
  needs_follow_up: boolean;
  follow_up_reason: string | null;
  follow_up_resolved: boolean;
  prompt_version: number;
  model_used: string | null;
  cost_usd: number;
  latency_ms: number;
  processed_at: string | null;
  acted_at: string | null;
}

export interface LearningVersion {
  version: number;
  category: EmailCategory | null;
  rule_text: string;
  edit_summary: string;
  source_email_id: string | null;
  active: boolean;
  created_at: string;
  rolled_back_at: string | null;
}

export interface CategoryGate {
  category: EmailCategory;
  consecutive_unedited: number;
  auto_send_enabled: boolean;
  revoked_reason: string | null;
  total_sent_unchanged: number;
  total_edited: number;
  total_rewritten: number;
  total_auto_sent: number;
  updated_at: string;
}
