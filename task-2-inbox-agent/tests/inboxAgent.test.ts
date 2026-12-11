import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { getConfig, PATHS } from "../src/config.js";
import { InboxDatabase } from "../src/db.js";
import { LlmClient } from "../src/llm.js";
import { buildDraftSystemPrompt } from "../src/prompts.js";
import { EMAIL_CATEGORIES, IncomingEmailInputSchema } from "../src/schemas.js";
import { buildServer } from "../src/server.js";
import { Task1Client } from "../src/task1Client.js";

function createTestServer(overrides?: { mockTask1?: boolean; task1ApiUrl?: string }) {
  const baseConfig = getConfig();
  const config = {
    ...baseConfig,
    mockLlm: true,
    mockTask1: overrides?.mockTask1 ?? true,
    task1ApiUrl: overrides?.task1ApiUrl ?? baseConfig.task1ApiUrl,
    dbPath: ":memory:",
  };
  const db = new InboxDatabase(":memory:");
  const task1 = new Task1Client({
    baseUrl: config.task1ApiUrl,
    mockMode: config.mockTask1,
    maxRetries: 0,
    timeoutMs: 500,
  });
  const llm = new LlmClient(config, db);
  return buildServer({ config, db, task1, llm });
}

test("dataset contains 50+ realistic emails covering all 6 categories", () => {
  const datasetPath = path.join(PATHS.dataDir, "emails.json");
  const raw = JSON.parse(fs.readFileSync(datasetPath, "utf8")) as Array<
    Record<string, unknown>
  >;
  assert.ok(raw.length >= 50, `Expected >= 50 emails, got ${raw.length}`);

  const counts = new Map<string, number>();
  for (const item of raw) {
    IncomingEmailInputSchema.parse(item);
    const cat = String(item.expected_category);
    counts.set(cat, (counts.get(cat) ?? 0) + 1);
  }
  for (const cat of EMAIL_CATEGORIES) {
    assert.ok(
      (counts.get(cat) ?? 0) >= 8,
      `Expected >= 8 emails for ${cat}, got ${counts.get(cat) ?? 0}`
    );
  }
});

test("ingest, process, and send_unchanged flow via Fastify API", async () => {
  const { app, db } = createTestServer();
  try {
    const ingestRes = await app.inject({
      method: "POST",
      url: "/api/emails/ingest",
      payload: {
        from_name: "Maya Lin",
        from_email: "maya@example.com",
        subject: "How do I enable Stripe recurring billing?",
        body: "Where do I turn on recurring subscriptions in Brilliant Directories?",
      },
    });
    assert.equal(ingestRes.statusCode, 201);
    const { email } = ingestRes.json() as { email: { id: string } };

    const processRes = await app.inject({
      method: "POST",
      url: `/api/emails/${email.id}/process`,
    });
    assert.equal(processRes.statusCode, 200);
    const processed = processRes.json() as {
      email: { category: string; status: string; sources: unknown[] };
    };
    assert.equal(processed.email.category, "how_to");
    assert.equal(processed.email.status, "pending_review");
    assert.ok(processed.email.sources.length > 0);

    const actionRes = await app.inject({
      method: "POST",
      url: `/api/emails/${email.id}/action`,
      payload: { action: "send_unchanged" },
    });
    assert.equal(actionRes.statusCode, 200);
    const acted = actionRes.json() as {
      email: { status: string };
      gate: { consecutive_unedited: number; auto_send_enabled: boolean };
    };
    assert.equal(acted.email.status, "sent_unchanged");
    assert.equal(acted.gate.consecutive_unedited, 1);
    assert.equal(acted.gate.auto_send_enabled, false);
  } finally {
    await app.close();
    db.close();
  }
});

test("20-in-a-row auto-send gate unlocks at 20 and revokes on edit", async () => {
  const { app, db, agent } = createTestServer();
  try {
    for (let i = 1; i <= 20; i++) {
      const em = db.insertEmail({
        id: `streak_${i}`,
        from_name: "Customer",
        from_email: "cust@example.com",
        subject: "How do I configure search radius?",
        body: "How do I set default search radius to 25 miles?",
      });
      await agent.processEmail(em.id);
      const res = await agent.applyHumanAction(em.id, {
        action: "send_unchanged",
      });
      if (i < 20) {
        assert.equal(res.gate.auto_send_enabled, false);
      } else {
        assert.equal(res.gate.auto_send_enabled, true);
        assert.equal(res.gate.consecutive_unedited, 20);
      }
    }

    // 21st how_to email should auto-send!
    const em21 = db.insertEmail({
      id: "streak_21",
      from_name: "Customer 21",
      from_email: "cust21@example.com",
      subject: "How do I configure Stripe?",
      body: "How do I set up Stripe recurring billing?",
    });
    const autoRes = await agent.processEmail(em21.id);
    assert.equal(autoRes.autoSent, true);
    assert.equal(autoRes.email.status, "auto_sent");

    // Human edit revokes auto-send and resets streak
    const revokeRes = await agent.applyHumanAction(em21.id, {
      action: "edit",
      final_body: "Updated human-edited reply with extra detail.",
    });
    assert.equal(revokeRes.gate.auto_send_enabled, false);
    assert.equal(revokeRes.gate.consecutive_unedited, 0);
    assert.ok(revokeRes.gate.revoked_reason?.includes("revoked"));
  } finally {
    await app.close();
    db.close();
  }
});

test("versioned learning loop supports edit extraction and one-click rollback", async () => {
  const { app, db, agent } = createTestServer();
  try {
    const em = db.insertEmail({
      id: "learn_1",
      from_name: "Alex",
      from_email: "alex@example.com",
      subject: "How to export member CSV?",
      body: "Where is the CSV export button?",
    });
    await agent.processEmail(em.id);
    const res = await agent.applyHumanAction(em.id, {
      action: "rewrite",
      final_subject: "Re: Exporting Your Member CSV",
      final_body: "Hi Alex, go to Members > Export Members in your Admin Dashboard.",
    });
    assert.ok(res.learnedVersion);
    assert.equal(res.learnedVersion.version, 1);
    assert.equal(db.getCurrentPromptVersion(), 2);

    const promptWithRule = buildDraftSystemPrompt(db.getActiveLearningRules("how_to"));
    assert.ok(promptWithRule.includes(res.learnedVersion.rule_text));

    const rollbackRes = await app.inject({
      method: "POST",
      url: `/api/learning/${res.learnedVersion.version}/rollback`,
    });
    assert.equal(rollbackRes.statusCode, 200);
    assert.equal(db.getCurrentPromptVersion(), 1);
    assert.equal(db.getActiveLearningRules("how_to").length, 0);
  } finally {
    await app.close();
    db.close();
  }
});

test("Task 1 low confidence escalation is surfaced and flagged for follow-up", async () => {
  const { app, db, agent } = createTestServer();
  try {
    const em = db.insertEmail({
      id: "esc_email_1",
      from_name: "Pat",
      from_email: "pat@example.com",
      subject: "How to configure custom quantum module?",
      body: "Can you explain the custom quantum unsupported unknown feature?",
    });
    const res = await agent.processEmail(em.id);
    assert.equal(res.email.task1_confident, false);
    assert.equal(res.email.escalation_ticket_id, "esc_mock_001");
    assert.equal(res.email.needs_follow_up, true);
  } finally {
    await app.close();
    db.close();
  }
});

test("returns 503 when Task 1 API is unreachable", async () => {
  const { app, db } = createTestServer({
    mockTask1: false,
    task1ApiUrl: "http://127.0.0.1:59999",
  });
  try {
    const ingestRes = await app.inject({
      method: "POST",
      url: "/api/emails/ingest",
      payload: {
        from_name: "Sam",
        from_email: "sam@example.com",
        subject: "How do I configure SSL?",
        body: "Need help with SSL setup.",
      },
    });
    const { email } = ingestRes.json() as { email: { id: string } };
    const processRes = await app.inject({
      method: "POST",
      url: `/api/emails/${email.id}/process`,
    });
    assert.equal(processRes.statusCode, 503);
    const body = processRes.json() as { error: string };
    assert.ok(body.error.includes("Task 1"));
  } finally {
    await app.close();
    db.close();
  }
});
