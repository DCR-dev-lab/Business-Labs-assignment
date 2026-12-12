import {
  Task1AskResponseSchema,
  Task1HealthSchema,
  Task1SearchResponseSchema,
  type Task1AskResponse,
  type Task1Health,
  type Task1SearchResponse,
} from "./schemas.js";

export class Task1UnavailableError extends Error {
  constructor(message: string, public readonly causeError?: unknown) {
    super(message);
    this.name = "Task1UnavailableError";
  }
}

export interface Task1ClientOptions {
  baseUrl: string;
  mockMode?: boolean;
  maxRetries?: number;
  timeoutMs?: number;
}

export class Task1Client {
  private readonly baseUrl: string;
  private readonly mockMode: boolean;
  private readonly maxRetries: number;
  private readonly timeoutMs: number;

  constructor(options: Task1ClientOptions) {
    this.baseUrl = options.baseUrl.replace(/\/+$/, "");
    this.mockMode = options.mockMode ?? false;
    this.maxRetries = options.maxRetries ?? 2;
    this.timeoutMs = options.timeoutMs ?? 8000;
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

  private async fetchWithRetry(
    pathname: string,
    init: RequestInit
  ): Promise<unknown> {
    const url = `${this.baseUrl}${pathname}`;
    let lastError: unknown;

    for (let attempt = 0; attempt <= this.maxRetries; attempt++) {
      try {
        return await this.withHardTimeout(
          (async () => {
            const response = await fetch(url, {
              ...init,
              signal: AbortSignal.timeout(this.timeoutMs),
              headers: {
                "Content-Type": "application/json",
                ...(init.headers ?? {}),
              },
            });

            if (!response.ok) {
              const text = await response.text().catch(() => "");
              if (
                (response.status === 429 || response.status >= 500) &&
                attempt < this.maxRetries
              ) {
                throw new Error(
                  `RETRYABLE_HTTP_${response.status}:${text.slice(0, 200)}`
                );
              }
              throw new Task1UnavailableError(
                `Task 1 API returned HTTP ${response.status} on ${pathname}: ${text.slice(0, 200)}`
              );
            }

            return (await response.json()) as unknown;
          })(),
          this.timeoutMs + 1000,
          `Task 1 ${pathname}`
        );
      } catch (err) {
        lastError = err;
        if (err instanceof Task1UnavailableError) {
          throw err;
        }
        if (attempt < this.maxRetries) {
          await this.sleep(Math.min(4000, 250 * 2 ** attempt));
          continue;
        }
      }
    }

    const msg =
      lastError instanceof Error ? lastError.message : String(lastError);
    throw new Task1UnavailableError(
      `Task 1 API unreachable at ${this.baseUrl} (${pathname}): ${msg}`,
      lastError
    );
  }

  private sleep(ms: number): Promise<void> {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  async health(): Promise<Task1Health> {
    if (this.mockMode) {
      return {
        status: "ok",
        articles_indexed: 450,
        images_indexed: 320,
        last_sync: new Date().toISOString(),
      };
    }
    const raw = await this.fetchWithRetry("/health", { method: "GET" });
    return Task1HealthSchema.parse(raw);
  }

  async ask(params: {
    question: string;
    context?: string;
    top_k?: number;
  }): Promise<Task1AskResponse> {
    if (this.mockMode) {
      return this.mockAsk(params.question);
    }
    const raw = await this.fetchWithRetry("/api/v1/ask", {
      method: "POST",
      body: JSON.stringify({
        question: params.question,
        context: params.context ?? "",
        top_k: params.top_k ?? 5,
      }),
    });
    return Task1AskResponseSchema.parse(raw);
  }

  async search(params: {
    query: string;
    top_k?: number;
  }): Promise<Task1SearchResponse> {
    if (this.mockMode) {
      return this.mockSearch(params.query);
    }
    const raw = await this.fetchWithRetry("/api/v1/search", {
      method: "POST",
      body: JSON.stringify({
        query: params.query,
        top_k: params.top_k ?? 5,
      }),
    });
    return Task1SearchResponseSchema.parse(raw);
  }

  private mockAsk(question: string): Task1AskResponse {
    const q = question.toLowerCase();
    if (q.includes("custom quantum") || q.includes("unsupported unknown")) {
      return {
        answer:
          "I do not have a verified answer for this in the Knowledge Brain. Escalated to a human expert.",
        confident: false,
        sources: [],
        escalation_ticket_id: "esc_mock_001",
        model_used: "mock-task1",
        cost_usd: 0,
        latency_ms: 15,
      };
    }
    return {
      answer: `Based on our Brilliant Directories documentation for "${question.slice(0, 80)}", you can configure this directly in Admin > Settings or Finance > Payment Settings.`,
      confident: true,
      sources: [
        {
          title: "Knowledge Base Guide",
          url: "https://support.brilliantdirectories.com/support/solutions/articles/12000000001",
          category: "General",
          folder: "Configuration",
          snippet: "Navigate to Admin > Settings to update this configuration.",
          image_notes: ["Screenshot shows the main Settings toggle panel."],
        },
      ],
      escalation_ticket_id: null,
      model_used: "mock-task1",
      cost_usd: 0,
      latency_ms: 20,
    };
  }

  private mockSearch(query: string): Task1SearchResponse {
    return {
      results: [
        {
          title: `Guide matching: ${query.slice(0, 40)}`,
          url: "https://support.brilliantdirectories.com/support/solutions/articles/12000000002",
          category: "Documentation",
          folder: "Setup",
          content: "Step-by-step instructions from the Help Center.",
          image_descriptions: ["Screenshot of admin dashboard settings"],
          score: 0.89,
        },
      ],
    };
  }
}
