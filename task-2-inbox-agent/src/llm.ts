import crypto from "node:crypto";
import { z } from "zod";
import type { AppConfig } from "./config.js";
import type { InboxDatabase } from "./db.js";

export interface LlmCallResult<T> {
  data: T;
  modelUsed: string;
  costUsd: number;
  latencyMs: number;
  cached: boolean;
}

export interface GenerateStructuredParams<T> {
  task: "classify" | "draft" | "learn" | "eval";
  model?: string;
  systemPrompt: string;
  userPrompt: string;
  schema: z.ZodType<T>;
  temperature?: number;
  bypassCache?: boolean;
}

const MODEL_PRICING_PER_1M: Record<string, { input: number; output: number }> = {
  "gemini-3.5-flash-lite": { input: 0.1, output: 0.4 },
  "gemini-3.6-flash": { input: 0.3, output: 2.5 },
  "gemini-2.5-flash-lite": { input: 0.1, output: 0.4 },
  "gemini-2.5-flash": { input: 0.3, output: 2.5 },
  "claude-3-5-haiku-latest": { input: 0.8, output: 4.0 },
  "claude-sonnet-4-5": { input: 3.0, output: 15.0 },
};

function estimateCostUsd(
  model: string,
  inputTokens: number,
  outputTokens: number
): number {
  const pricing = MODEL_PRICING_PER_1M[model] ?? { input: 0.3, output: 2.5 };
  return Number(
    (
      (inputTokens * pricing.input + outputTokens * pricing.output) /
      1_000_000
    ).toFixed(6)
  );
}

function stripJsonFences(raw: string): string {
  const trimmed = raw.trim();
  const fenceMatch = trimmed.match(/^```(?:json)?\s*([\s\S]*?)\s*```$/i);
  return fenceMatch?.[1] ? fenceMatch[1].trim() : trimmed;
}

export class LlmClient {
  private activeRequests = 0;
  private readonly maxConcurrent = 3;
  private readonly queue: Array<() => void> = [];

  constructor(
    private readonly config: AppConfig,
    private readonly db?: InboxDatabase
  ) {}

  private async acquireSlot(): Promise<void> {
    if (this.activeRequests < this.maxConcurrent) {
      this.activeRequests += 1;
      return;
    }
    await new Promise<void>((resolve) => {
      this.queue.push(() => {
        this.activeRequests += 1;
        resolve();
      });
    });
  }

  private releaseSlot(): void {
    this.activeRequests = Math.max(0, this.activeRequests - 1);
    const next = this.queue.shift();
    if (next) next();
  }

  async generateStructured<T>(
    params: GenerateStructuredParams<T>
  ): Promise<LlmCallResult<T>> {
    const model =
      params.model ??
      (params.task === "classify"
        ? this.config.defaultFastModel
        : this.config.defaultStrongModel);

    if (this.config.mockLlm) {
      const mockObj = this.generateMockResponse(params.task, params.userPrompt);
      const parsed = params.schema.parse(mockObj);
      return {
        data: parsed,
        modelUsed: `mock:${model}`,
        costUsd: 0,
        latencyMs: 12,
        cached: false,
      };
    }

    const cacheKey = crypto
      .createHash("sha256")
      .update(
        JSON.stringify({
          provider: this.config.llmProvider,
          model,
          systemPrompt: params.systemPrompt,
          userPrompt: params.userPrompt,
        })
      )
      .digest("hex");

    if (!params.bypassCache && this.db) {
      const cached = this.db.getCachedLlm(cacheKey);
      if (cached) {
        const parsed = params.schema.parse(JSON.parse(cached.response_json));
        return {
          data: parsed,
          modelUsed: cached.model_used,
          costUsd: 0,
          latencyMs: 1,
          cached: true,
        };
      }
    }

    await this.acquireSlot();
    const start = Date.now();
    try {
      const rawResult =
        this.config.llmProvider === "anthropic"
          ? await this.callAnthropic(model, params)
          : await this.callGemini(model, params);

      const cleaned = stripJsonFences(rawResult.text);
      const parsedJson = JSON.parse(cleaned) as unknown;
      const validated = params.schema.parse(parsedJson);
      const latencyMs = Date.now() - start;
      const costUsd = estimateCostUsd(
        model,
        rawResult.inputTokens,
        rawResult.outputTokens
      );

      if (!params.bypassCache && this.db) {
        this.db.setCachedLlm(cacheKey, JSON.stringify(validated), model);
      }

      return {
        data: validated,
        modelUsed: model,
        costUsd,
        latencyMs,
        cached: false,
      };
    } finally {
      this.releaseSlot();
    }
  }

  private async callGemini<T>(
    model: string,
    params: GenerateStructuredParams<T>
  ): Promise<{ text: string; inputTokens: number; outputTokens: number }> {
    if (!this.config.geminiApiKey) {
      throw new Error(
        "GEMINI_API_KEY is missing. Set GEMINI_API_KEY or enable MOCK_LLM=true."
      );
    }
    const url = `https://generativelanguage.googleapis.com/v1beta/models/${encodeURIComponent(
      model
    )}:generateContent?key=${encodeURIComponent(this.config.geminiApiKey)}`;

    const body = {
      systemInstruction: { parts: [{ text: params.systemPrompt }] },
      contents: [{ role: "user", parts: [{ text: params.userPrompt }] }],
      generationConfig: {
        temperature: params.temperature ?? 0.2,
        responseMimeType: "application/json",
      },
    };

    const data = await this.fetchJsonWithBackoff(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });

    const resp = data as {
      candidates?: Array<{
        content?: { parts?: Array<{ text?: string }> };
      }>;
      usageMetadata?: {
        promptTokenCount?: number;
        candidatesTokenCount?: number;
      };
    };

    const text = resp.candidates?.[0]?.content?.parts?.[0]?.text;
    if (!text) {
      throw new Error("Gemini API returned empty response");
    }

    return {
      text,
      inputTokens: resp.usageMetadata?.promptTokenCount ?? 300,
      outputTokens: resp.usageMetadata?.candidatesTokenCount ?? 150,
    };
  }

  private async callAnthropic<T>(
    model: string,
    params: GenerateStructuredParams<T>
  ): Promise<{ text: string; inputTokens: number; outputTokens: number }> {
    if (!this.config.anthropicApiKey) {
      throw new Error(
        "ANTHROPIC_API_KEY is missing. Set ANTHROPIC_API_KEY or switch LLM_PROVIDER=gemini."
      );
    }

    const body = {
      model,
      max_tokens: 1500,
      temperature: params.temperature ?? 0.2,
      system: `${params.systemPrompt}\n\nReturn ONLY valid JSON matching the requested schema.`,
      messages: [{ role: "user", content: params.userPrompt }],
    };

    const data = await this.fetchJsonWithBackoff(
      "https://api.anthropic.com/v1/messages",
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "x-api-key": this.config.anthropicApiKey,
          "anthropic-version": "2023-06-01",
        },
        body: JSON.stringify(body),
      }
    );

    const resp = data as {
      content?: Array<{ type?: string; text?: string }>;
      usage?: { input_tokens?: number; output_tokens?: number };
    };

    const text = resp.content?.find((c) => c.type === "text")?.text;
    if (!text) {
      throw new Error("Anthropic API returned empty response");
    }

    return {
      text,
      inputTokens: resp.usage?.input_tokens ?? 300,
      outputTokens: resp.usage?.output_tokens ?? 150,
    };
  }

  private async withHardTimeout<T>(
    promise: Promise<T>,
    ms: number,
    label: string
  ): Promise<T> {
    let timer: ReturnType<typeof setTimeout> | undefined;
    try {
      return await Promise.race([
        promise,
        new Promise<never>((_, reject) => {
          timer = setTimeout(
            () => reject(new Error(`${label} timed out after ${ms}ms`)),
            ms
          );
        }),
      ]);
    } finally {
      if (timer !== undefined) clearTimeout(timer);
    }
  }

  private async fetchJsonWithBackoff(
    url: string,
    init: RequestInit
  ): Promise<unknown> {
    const maxRetries = 3;
    const requestTimeoutMs = 20000;
    let lastError: unknown;

    for (let attempt = 0; attempt <= maxRetries; attempt++) {
      try {
        const result = await this.withHardTimeout(
          (async () => {
            const response = await fetch(url, {
              ...init,
              signal: AbortSignal.timeout(requestTimeoutMs),
            });
            if (response.ok) {
              return { ok: true as const, data: (await response.json()) as unknown };
            }
            const errText = await response.text().catch(() => "");
            const retryAfterSec = Number(response.headers.get("retry-after") ?? "");
            return {
              ok: false as const,
              status: response.status,
              errText,
              retryAfterMs: Number.isFinite(retryAfterSec) && retryAfterSec > 0
                ? Math.min(10000, retryAfterSec * 1000)
                : null,
            };
          })(),
          requestTimeoutMs + 2000,
          "LLM API request"
        );

        if (result.ok) {
          return result.data;
        }

        if (
          (result.status === 429 || result.status >= 500) &&
          attempt < maxRetries
        ) {
          const delayMs =
            result.retryAfterMs ?? Math.min(8000, 1000 * 2 ** attempt);
          await new Promise((r) => setTimeout(r, delayMs));
          continue;
        }

        throw new Error(
          `LLM API error (${result.status}): ${result.errText.slice(0, 250)}`
        );
      } catch (err) {
        lastError = err;
        const msg = err instanceof Error ? err.message : String(err);
        // Do not retry non-retryable HTTP 4xx errors (other than 429 handled above)
        if (msg.startsWith("LLM API error (4")) {
          throw err;
        }
        if (attempt < maxRetries) {
          await new Promise((r) =>
            setTimeout(r, Math.min(8000, 1000 * 2 ** attempt))
          );
          continue;
        }
      }
    }

    throw lastError instanceof Error
      ? lastError
      : new Error("LLM API failed after retries");
  }

  private generateMockResponse(
    task: "classify" | "draft" | "learn" | "eval",
    userPrompt: string
  ): unknown {
    const lower = userPrompt.toLowerCase();

    if (task === "classify") {
      let category:
        | "how_to"
        | "new_project"
        | "refund"
        | "complaint"
        | "quote"
        | "follow_up" = "how_to";
      let needsFollowUp = false;
      let urgency: "low" | "medium" | "high" = "medium";

      if (lower.includes("refund") || lower.includes("cancel") || lower.includes("chargeback")) {
        category = "refund";
        urgency = "high";
        needsFollowUp = true;
      } else if (
        lower.includes("broken") ||
        lower.includes("terrible") ||
        lower.includes("disappointed") ||
        lower.includes("unacceptable") ||
        lower.includes("complaint")
      ) {
        category = "complaint";
        urgency = "high";
        needsFollowUp = true;
      } else if (
        lower.includes("quote") ||
        lower.includes("pricing") ||
        lower.includes("how much") ||
        lower.includes("estimate")
      ) {
        category = "quote";
        needsFollowUp = true;
      } else if (
        lower.includes("new project") ||
        lower.includes("build a") ||
        lower.includes("launch a") ||
        lower.includes("redesign") ||
        lower.includes("custom integration")
      ) {
        category = "new_project";
        needsFollowUp = true;
      } else if (
        lower.includes("following up") ||
        lower.includes("checking in") ||
        lower.includes("any update") ||
        lower.includes("circling back")
      ) {
        category = "follow_up";
        needsFollowUp = true;
      }

      return {
        category,
        confidence: 0.92,
        summary: `Customer inquiry categorized as ${category}.`,
        product_question:
          category === "how_to" || category === "new_project" || category === "quote"
            ? userPrompt.slice(0, 140)
            : null,
        needs_follow_up: needsFollowUp,
        follow_up_reason: needsFollowUp
          ? `Track ${category} response and confirm resolution`
          : null,
        urgency,
      };
    }

    if (task === "draft") {
      const escalated = lower.includes("escalation_ticket_id: esc_");
      return {
        subject: "Re: Your Brilliant Directories Inquiry",
        body: escalated
          ? "Hi there,\n\nThank you for reaching out! I've escalated your question to our senior technical specialist so we can give you a verified answer shortly. We'll follow up as soon as they confirm.\n\nBest regards,\nAI Tech Consulting Team"
          : "Hi there,\n\nThank you for reaching out! Based on our product documentation, you can configure this directly in your Admin Dashboard under Settings. Please let us know if you'd like us to walk through the setup with you.\n\nBest regards,\nAI Tech Consulting Team",
        confidence: escalated ? 0.45 : 0.91,
        needs_follow_up: escalated || lower.includes("quote") || lower.includes("refund"),
        follow_up_reason: escalated
          ? "Awaiting human expert escalation resolution"
          : null,
      };
    }

    if (task === "learn") {
      return {
        rule_text:
          "Keep replies concise, include direct Admin navigation paths, and close with a clear next step.",
        edit_summary: "Refined tone and added explicit next-step callout",
        applies_to_category: null,
      };
    }

    return { score: 0.9, rationale: "Accurate, polite, and grounded." };
  }
}
