import fs from "node:fs";
import path from "node:path";
import { DatabaseSync } from "node:sqlite";
import {
  EMAIL_CATEGORIES,
  type CategoryGate,
  type EmailCategory,
  type EmailRecord,
  type EmailStatus,
  type HumanActionType,
  type IncomingEmailInput,
  type LearningVersion,
  type Task1Source,
} from "./schemas.js";

interface RawEmailRow {
  id: string;
  from_name: string;
  from_email: string;
  subject: string;
  body: string;
  received_at: string;
  status: string;
  category: string | null;
  urgency: string | null;
  classification_confidence: number | null;
  summary: string | null;
  draft_subject: string | null;
  draft_body: string | null;
  final_subject: string | null;
  final_body: string | null;
  draft_confidence: number | null;
  sources_json: string;
  task1_confident: number | null;
  escalation_ticket_id: string | null;
  needs_follow_up: number;
  follow_up_reason: string | null;
  follow_up_resolved: number;
  prompt_version: number;
  model_used: string | null;
  cost_usd: number;
  latency_ms: number;
  processed_at: string | null;
  acted_at: string | null;
}

export class InboxDatabase {
  private readonly db: DatabaseSync;

  constructor(dbPath: string) {
    if (dbPath !== ":memory:") {
      fs.mkdirSync(path.dirname(dbPath), { recursive: true });
    }
    this.db = new DatabaseSync(dbPath);
    this.initSchema();
  }

  private initSchema(): void {
    this.db.exec(`
      PRAGMA journal_mode = WAL;

      CREATE TABLE IF NOT EXISTS emails (
        id TEXT PRIMARY KEY,
        from_name TEXT NOT NULL,
        from_email TEXT NOT NULL,
        subject TEXT NOT NULL,
        body TEXT NOT NULL,
        received_at TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'new',
        category TEXT,
        urgency TEXT,
        classification_confidence REAL,
        summary TEXT,
        draft_subject TEXT,
        draft_body TEXT,
        final_subject TEXT,
        final_body TEXT,
        draft_confidence REAL,
        sources_json TEXT NOT NULL DEFAULT '[]',
        task1_confident INTEGER,
        escalation_ticket_id TEXT,
        needs_follow_up INTEGER NOT NULL DEFAULT 0,
        follow_up_reason TEXT,
        follow_up_resolved INTEGER NOT NULL DEFAULT 0,
        prompt_version INTEGER NOT NULL DEFAULT 1,
        model_used TEXT,
        cost_usd REAL NOT NULL DEFAULT 0,
        latency_ms INTEGER NOT NULL DEFAULT 0,
        processed_at TEXT,
        acted_at TEXT
      );

      CREATE TABLE IF NOT EXISTS learning_versions (
        version INTEGER PRIMARY KEY AUTOINCREMENT,
        category TEXT,
        rule_text TEXT NOT NULL,
        edit_summary TEXT NOT NULL,
        source_email_id TEXT,
        active INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL,
        rolled_back_at TEXT
      );

      CREATE TABLE IF NOT EXISTS category_gates (
        category TEXT PRIMARY KEY,
        consecutive_unedited INTEGER NOT NULL DEFAULT 0,
        auto_send_enabled INTEGER NOT NULL DEFAULT 0,
        revoked_reason TEXT,
        total_sent_unchanged INTEGER NOT NULL DEFAULT 0,
        total_edited INTEGER NOT NULL DEFAULT 0,
        total_rewritten INTEGER NOT NULL DEFAULT 0,
        total_auto_sent INTEGER NOT NULL DEFAULT 0,
        updated_at TEXT NOT NULL
      );

      CREATE TABLE IF NOT EXISTS llm_cache (
        cache_key TEXT PRIMARY KEY,
        response_json TEXT NOT NULL,
        model_used TEXT NOT NULL,
        created_at TEXT NOT NULL
      );
    `);

    const now = new Date().toISOString();
    const insertGate = this.db.prepare(`
      INSERT OR IGNORE INTO category_gates (
        category, consecutive_unedited, auto_send_enabled, revoked_reason,
        total_sent_unchanged, total_edited, total_rewritten, total_auto_sent, updated_at
      ) VALUES (?, 0, 0, NULL, 0, 0, 0, 0, ?)
    `);
    for (const cat of EMAIL_CATEGORIES) {
      insertGate.run(cat, now);
    }
  }

  close(): void {
    this.db.close();
  }

  private mapEmailRow(row: RawEmailRow): EmailRecord {
    let sources: Task1Source[] = [];
    try {
      sources = JSON.parse(row.sources_json) as Task1Source[];
    } catch {
      sources = [];
    }
    return {
      id: row.id,
      from_name: row.from_name,
      from_email: row.from_email,
      subject: row.subject,
      body: row.body,
      received_at: row.received_at,
      status: row.status as EmailStatus,
      category: (row.category as EmailCategory | null) ?? null,
      urgency: (row.urgency as "low" | "medium" | "high" | null) ?? null,
      classification_confidence: row.classification_confidence,
      summary: row.summary,
      draft_subject: row.draft_subject,
      draft_body: row.draft_body,
      final_subject: row.final_subject,
      final_body: row.final_body,
      draft_confidence: row.draft_confidence,
      sources,
      task1_confident:
        row.task1_confident === null ? null : row.task1_confident === 1,
      escalation_ticket_id: row.escalation_ticket_id,
      needs_follow_up: row.needs_follow_up === 1,
      follow_up_reason: row.follow_up_reason,
      follow_up_resolved: row.follow_up_resolved === 1,
      prompt_version: row.prompt_version,
      model_used: row.model_used,
      cost_usd: row.cost_usd,
      latency_ms: row.latency_ms,
      processed_at: row.processed_at,
      acted_at: row.acted_at,
    };
  }

  insertEmail(input: IncomingEmailInput): EmailRecord {
    const id =
      input.id ??
      `email_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
    const receivedAt = input.received_at ?? new Date().toISOString();
    this.db
      .prepare(
        `INSERT OR REPLACE INTO emails (
          id, from_name, from_email, subject, body, received_at, status
        ) VALUES (?, ?, ?, ?, ?, ?, 'new')`
      )
      .run(
        id,
        input.from_name,
        input.from_email,
        input.subject,
        input.body,
        receivedAt
      );
    const created = this.getEmail(id);
    if (!created) {
      throw new Error(`Failed to retrieve inserted email ${id}`);
    }
    return created;
  }

  getEmail(id: string): EmailRecord | null {
    const row = this.db
      .prepare("SELECT * FROM emails WHERE id = ?")
      .get(id) as unknown as RawEmailRow | undefined;
    return row ? this.mapEmailRow(row) : null;
  }

  listEmails(status?: EmailStatus): EmailRecord[] {
    const rows = status
      ? (this.db
          .prepare(
            "SELECT * FROM emails WHERE status = ? ORDER BY received_at DESC"
          )
          .all(status) as unknown as RawEmailRow[])
      : (this.db
          .prepare("SELECT * FROM emails ORDER BY received_at DESC")
          .all() as unknown as RawEmailRow[]);
    return rows.map((r) => this.mapEmailRow(r));
  }

  updateProcessedEmail(
    id: string,
    update: {
      status: EmailStatus;
      category: EmailCategory;
      urgency: "low" | "medium" | "high";
      classification_confidence: number;
      summary: string;
      draft_subject: string;
      draft_body: string;
      final_subject: string | null;
      final_body: string | null;
      draft_confidence: number;
      sources: Task1Source[];
      task1_confident: boolean | null;
      escalation_ticket_id: string | null;
      needs_follow_up: boolean;
      follow_up_reason: string | null;
      prompt_version: number;
      model_used: string;
      cost_usd: number;
      latency_ms: number;
    }
  ): EmailRecord {
    const now = new Date().toISOString();
    this.db
      .prepare(
        `UPDATE emails SET
          status = ?,
          category = ?,
          urgency = ?,
          classification_confidence = ?,
          summary = ?,
          draft_subject = ?,
          draft_body = ?,
          final_subject = ?,
          final_body = ?,
          draft_confidence = ?,
          sources_json = ?,
          task1_confident = ?,
          escalation_ticket_id = ?,
          needs_follow_up = ?,
          follow_up_reason = ?,
          prompt_version = ?,
          model_used = ?,
          cost_usd = ?,
          latency_ms = ?,
          processed_at = ?,
          acted_at = CASE WHEN ? = 'auto_sent' THEN ? ELSE acted_at END
        WHERE id = ?`
      )
      .run(
        update.status,
        update.category,
        update.urgency,
        update.classification_confidence,
        update.summary,
        update.draft_subject,
        update.draft_body,
        update.final_subject,
        update.final_body,
        update.draft_confidence,
        JSON.stringify(update.sources),
        update.task1_confident === null ? null : update.task1_confident ? 1 : 0,
        update.escalation_ticket_id,
        update.needs_follow_up ? 1 : 0,
        update.follow_up_reason,
        update.prompt_version,
        update.model_used,
        update.cost_usd,
        update.latency_ms,
        now,
        update.status,
        now,
        id
      );
    const updated = this.getEmail(id);
    if (!updated) throw new Error(`Email ${id} not found after update`);
    return updated;
  }

  recordHumanAction(
    id: string,
    status: EmailStatus,
    finalSubject: string,
    finalBody: string
  ): EmailRecord {
    const now = new Date().toISOString();
    this.db
      .prepare(
        `UPDATE emails SET
          status = ?,
          final_subject = ?,
          final_body = ?,
          acted_at = ?
        WHERE id = ?`
      )
      .run(status, finalSubject, finalBody, now, id);
    const updated = this.getEmail(id);
    if (!updated) throw new Error(`Email ${id} not found`);
    return updated;
  }

  listFollowUps(): EmailRecord[] {
    const rows = this.db
      .prepare(
        `SELECT * FROM emails
         WHERE needs_follow_up = 1 AND follow_up_resolved = 0
         ORDER BY received_at DESC`
      )
      .all() as unknown as RawEmailRow[];
    return rows.map((r) => this.mapEmailRow(r));
  }

  resolveFollowUp(id: string): EmailRecord {
    this.db
      .prepare("UPDATE emails SET follow_up_resolved = 1 WHERE id = ?")
      .run(id);
    const updated = this.getEmail(id);
    if (!updated) throw new Error(`Email ${id} not found`);
    return updated;
  }

  // --- Learning Versions ---

  addLearningVersion(input: {
    category: EmailCategory | null;
    rule_text: string;
    edit_summary: string;
    source_email_id: string | null;
  }): LearningVersion {
    const now = new Date().toISOString();
    const res = this.db
      .prepare(
        `INSERT INTO learning_versions (
          category, rule_text, edit_summary, source_email_id, active, created_at
        ) VALUES (?, ?, ?, ?, 1, ?)`
      )
      .run(
        input.category,
        input.rule_text,
        input.edit_summary,
        input.source_email_id,
        now
      );
    const version = Number(res.lastInsertRowid);
    return {
      version,
      category: input.category,
      rule_text: input.rule_text,
      edit_summary: input.edit_summary,
      source_email_id: input.source_email_id,
      active: true,
      created_at: now,
      rolled_back_at: null,
    };
  }

  listLearningVersions(): LearningVersion[] {
    const rows = this.db
      .prepare("SELECT * FROM learning_versions ORDER BY version DESC")
      .all() as unknown as Array<{
      version: number;
      category: string | null;
      rule_text: string;
      edit_summary: string;
      source_email_id: string | null;
      active: number;
      created_at: string;
      rolled_back_at: string | null;
    }>;
    return rows.map((r) => ({
      version: r.version,
      category: (r.category as EmailCategory | null) ?? null,
      rule_text: r.rule_text,
      edit_summary: r.edit_summary,
      source_email_id: r.source_email_id,
      active: r.active === 1,
      created_at: r.created_at,
      rolled_back_at: r.rolled_back_at,
    }));
  }

  getActiveLearningRules(category?: EmailCategory): LearningVersion[] {
    const allActive = this.listLearningVersions().filter((v) => v.active);
    if (!category) return allActive;
    return allActive.filter(
      (v) => v.category === null || v.category === category
    );
  }

  getCurrentPromptVersion(): number {
    const row = this.db
      .prepare(
        "SELECT COALESCE(MAX(version), 0) AS max_v FROM learning_versions WHERE active = 1"
      )
      .get() as unknown as { max_v: number };
    return 1 + (row?.max_v ?? 0);
  }

  rollbackLearningVersion(version: number): LearningVersion | null {
    const now = new Date().toISOString();
    this.db
      .prepare(
        "UPDATE learning_versions SET active = 0, rolled_back_at = ? WHERE version = ?"
      )
      .run(now, version);
    const all = this.listLearningVersions();
    return all.find((v) => v.version === version) ?? null;
  }

  // --- Category Gates (20-in-a-row auto-send & rollback) ---

  getGates(): CategoryGate[] {
    const rows = this.db
      .prepare("SELECT * FROM category_gates ORDER BY category ASC")
      .all() as unknown as Array<{
      category: string;
      consecutive_unedited: number;
      auto_send_enabled: number;
      revoked_reason: string | null;
      total_sent_unchanged: number;
      total_edited: number;
      total_rewritten: number;
      total_auto_sent: number;
      updated_at: string;
    }>;
    return rows.map((r) => ({
      category: r.category as EmailCategory,
      consecutive_unedited: r.consecutive_unedited,
      auto_send_enabled: r.auto_send_enabled === 1,
      revoked_reason: r.revoked_reason,
      total_sent_unchanged: r.total_sent_unchanged,
      total_edited: r.total_edited,
      total_rewritten: r.total_rewritten,
      total_auto_sent: r.total_auto_sent,
      updated_at: r.updated_at,
    }));
  }

  getGate(category: EmailCategory): CategoryGate {
    const gate = this.getGates().find((g) => g.category === category);
    if (!gate) {
      throw new Error(`Missing gate for category ${category}`);
    }
    return gate;
  }

  recordGateOutcome(
    category: EmailCategory,
    action: HumanActionType | "auto_sent",
    threshold = 20
  ): CategoryGate {
    const current = this.getGate(category);
    const now = new Date().toISOString();

    let consecutive = current.consecutive_unedited;
    let autoSend = current.auto_send_enabled;
    let revokedReason = current.revoked_reason;
    let sentUnchanged = current.total_sent_unchanged;
    let edited = current.total_edited;
    let rewritten = current.total_rewritten;
    let autoSent = current.total_auto_sent;

    if (action === "send_unchanged") {
      consecutive += 1;
      sentUnchanged += 1;
      if (consecutive >= threshold) {
        autoSend = true;
        revokedReason = null;
      }
    } else if (action === "auto_sent") {
      autoSent += 1;
    } else {
      // edit or rewrite resets streak and revokes auto-send if it was enabled
      if (autoSend) {
        revokedReason = `Auto-send revoked after human ${action} on ${now.slice(0, 10)}`;
      }
      autoSend = false;
      consecutive = 0;
      if (action === "edit") edited += 1;
      if (action === "rewrite") rewritten += 1;
    }

    this.db
      .prepare(
        `UPDATE category_gates SET
          consecutive_unedited = ?,
          auto_send_enabled = ?,
          revoked_reason = ?,
          total_sent_unchanged = ?,
          total_edited = ?,
          total_rewritten = ?,
          total_auto_sent = ?,
          updated_at = ?
        WHERE category = ?`
      )
      .run(
        consecutive,
        autoSend ? 1 : 0,
        revokedReason,
        sentUnchanged,
        edited,
        rewritten,
        autoSent,
        now,
        category
      );

    return this.getGate(category);
  }

  // --- LLM Cache ---

  getCachedLlm(cacheKey: string): { response_json: string; model_used: string } | null {
    const row = this.db
      .prepare(
        "SELECT response_json, model_used FROM llm_cache WHERE cache_key = ?"
      )
      .get(cacheKey) as unknown as
      | { response_json: string; model_used: string }
      | undefined;
    return row ?? null;
  }

  setCachedLlm(cacheKey: string, responseJson: string, modelUsed: string): void {
    const now = new Date().toISOString();
    this.db
      .prepare(
        `INSERT OR REPLACE INTO llm_cache (cache_key, response_json, model_used, created_at)
         VALUES (?, ?, ?, ?)`
      )
      .run(cacheKey, responseJson, modelUsed, now);
  }
}
