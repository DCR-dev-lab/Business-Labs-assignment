import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";
import Fastify, { type FastifyInstance } from "fastify";
import { z } from "zod";
import { InboxAgent } from "./agent.js";
import { getConfig, PATHS, type AppConfig } from "./config.js";
import { InboxDatabase } from "./db.js";
import { LlmClient } from "./llm.js";
import {
  EmailStatusSchema,
  HumanActionRequestSchema,
  IncomingEmailInputSchema,
} from "./schemas.js";
import { Task1Client, Task1UnavailableError } from "./task1Client.js";

export interface ServerDependencies {
  config?: AppConfig;
  db?: InboxDatabase;
  task1?: Task1Client;
  llm?: LlmClient;
}

export function buildServer(deps: ServerDependencies = {}): {
  app: FastifyInstance;
  db: InboxDatabase;
  agent: InboxAgent;
  config: AppConfig;
} {
  const config = deps.config ?? getConfig();
  const db = deps.db ?? new InboxDatabase(config.dbPath);
  const task1 =
    deps.task1 ??
    new Task1Client({
      baseUrl: config.task1ApiUrl,
      mockMode: config.mockTask1,
    });
  const llm = deps.llm ?? new LlmClient(config, db);
  const agent = new InboxAgent(config, db, task1, llm);

  const app = Fastify({ logger: false });

  app.get("/", async (_req, reply) => {
    const htmlPath = path.join(PATHS.publicDir, "index.html");
    const html = fs.readFileSync(htmlPath, "utf8");
    return reply.type("text/html; charset=utf-8").send(html);
  });

  app.get("/health", async () => {
    let task1Status = "unreachable";
    let task1Articles = 0;
    try {
      const h = await task1.health();
      task1Status = h.status;
      task1Articles = h.articles_indexed ?? 0;
    } catch {
      task1Status = "unreachable";
    }

    const emails = db.listEmails();
    const activeRules = db.getActiveLearningRules();
    return {
      status: "ok",
      service: "task-2-inbox-agent",
      port: config.port,
      task1_api_url: config.task1ApiUrl,
      task1_status: task1Status,
      task1_articles_indexed: task1Articles,
      llm_provider: config.llmProvider,
      mock_llm: config.mockLlm,
      total_emails: emails.length,
      pending_review: emails.filter((e) => e.status === "pending_review").length,
      active_learning_rules: activeRules.length,
      prompt_version: db.getCurrentPromptVersion(),
    };
  });

  app.get("/api/emails", async (req, reply) => {
    const query = req.query as { status?: string };
    if (query.status) {
      const parsed = EmailStatusSchema.safeParse(query.status);
      if (!parsed.success) {
        return reply.status(400).send({ error: "Invalid status filter" });
      }
      return { emails: db.listEmails(parsed.data) };
    }
    return { emails: db.listEmails() };
  });

  app.post("/api/emails/ingest", async (req, reply) => {
    const single = IncomingEmailInputSchema.safeParse(req.body);
    if (single.success) {
      const created = db.insertEmail(single.data);
      return reply.status(201).send({ email: created });
    }
    const batch = z
      .object({ emails: z.array(IncomingEmailInputSchema).min(1) })
      .safeParse(req.body);
    if (batch.success) {
      const created = batch.data.emails.map((e) => db.insertEmail(e));
      return reply.status(201).send({ emails: created, count: created.length });
    }
    return reply.status(400).send({
      error: "Invalid email payload",
      details: single.error.flatten(),
    });
  });

  app.post("/api/emails/seed-sample", async (_req, reply) => {
    const samplePath = path.join(PATHS.dataDir, "emails.json");
    if (!fs.existsSync(samplePath)) {
      return reply.status(404).send({ error: "Sample dataset not found" });
    }
    const raw = JSON.parse(fs.readFileSync(samplePath, "utf8")) as unknown[];
    const subset = raw.slice(0, 12);
    const created = [];
    for (const item of subset) {
      const parsed = IncomingEmailInputSchema.safeParse(item);
      if (parsed.success) {
        created.push(db.insertEmail(parsed.data));
      }
    }
    return reply.status(201).send({ count: created.length, emails: created });
  });

  app.post("/api/emails/:id/process", async (req, reply) => {
    const { id } = req.params as { id: string };
    try {
      const result = await agent.processEmail(id);
      return reply.send(result);
    } catch (err) {
      if (err instanceof Task1UnavailableError) {
        return reply.status(503).send({
          error: "Task 1 Knowledge Brain is unreachable",
          message: err.message,
        });
      }
      const message = err instanceof Error ? err.message : String(err);
      const status = message.includes("not found") ? 404 : 500;
      return reply.status(status).send({ error: message });
    }
  });

  app.post("/api/emails/:id/action", async (req, reply) => {
    const { id } = req.params as { id: string };
    const parsed = HumanActionRequestSchema.safeParse(req.body);
    if (!parsed.success) {
      return reply.status(400).send({
        error: "Invalid action payload",
        details: parsed.error.flatten(),
      });
    }
    try {
      const result = await agent.applyHumanAction(id, parsed.data);
      return reply.send(result);
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      const status = message.includes("not found") ? 404 : 400;
      return reply.status(status).send({ error: message });
    }
  });

  app.get("/api/followups", async () => {
    return { followups: db.listFollowUps() };
  });

  app.post("/api/followups/:id/resolve", async (req, reply) => {
    const { id } = req.params as { id: string };
    try {
      const email = db.resolveFollowUp(id);
      return reply.send({ email });
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      return reply.status(404).send({ error: message });
    }
  });

  app.get("/api/learning", async () => {
    return {
      prompt_version: db.getCurrentPromptVersion(),
      versions: db.listLearningVersions(),
    };
  });

  app.post("/api/learning/:version/rollback", async (req, reply) => {
    const { version } = req.params as { version: string };
    const versionNum = Number(version);
    if (!Number.isInteger(versionNum) || versionNum <= 0) {
      return reply.status(400).send({ error: "Invalid version number" });
    }
    const updated = db.rollbackLearningVersion(versionNum);
    if (!updated) {
      return reply.status(404).send({ error: `Version ${versionNum} not found` });
    }
    return reply.send({
      rolled_back: updated,
      prompt_version: db.getCurrentPromptVersion(),
    });
  });

  app.get("/api/gates", async () => {
    return {
      threshold: config.autoSendThreshold,
      gates: db.getGates(),
    };
  });

  return { app, db, agent, config };
}

async function main(): Promise<void> {
  const { app, config } = buildServer();
  await app.listen({ port: config.port, host: "0.0.0.0" });
  console.log(
    `Task 2 Inbox Agent listening on http://localhost:${config.port} (Task 1: ${config.task1ApiUrl})`
  );
}

const isDirectRun =
  process.argv[1] !== undefined &&
  import.meta.url === pathToFileURL(process.argv[1]).href;

if (isDirectRun) {
  main().catch((err) => {
    console.error("Failed to start Task 2 server:", err);
    process.exit(1);
  });
}
