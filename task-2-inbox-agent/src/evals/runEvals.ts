import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { InboxAgent } from "../agent.js";
import { getConfig, PATHS } from "../config.js";
import { InboxDatabase } from "../db.js";
import { LlmClient } from "../llm.js";
import { EMAIL_CATEGORIES, type EmailCategory } from "../schemas.js";
import { Task1Client } from "../task1Client.js";

interface DatasetEmail {
  id: string;
  from_name: string;
  from_email: string;
  subject: string;
  body: string;
  expected_category: EmailCategory;
  expected_follow_up: boolean;
}

export interface EvalCaseResult {
  key: string;
  emailId: string;
  expectedCategory: EmailCategory;
  predictedCategory: EmailCategory | null;
  categoryCorrect: boolean;
  qualityScore: number;
  costUsd: number;
  latencyMs: number;
  task1Confident: boolean | null;
  error: string | null;
}

export interface TierMetrics {
  model: string;
  phase: "before_learning" | "after_learning";
  total: number;
  completed: number;
  errors: number;
  correctCategory: number;
  accuracyPct: number;
  avgQualityScore: number;
  totalCostUsd: number;
  avgLatencyMs: number;
}

interface CheckpointFile {
  updatedAt: string;
  cases: Record<string, EvalCaseResult>;
}

const EVALS_DIR = path.join(PATHS.task2Root, "src", "evals");
const CHECKPOINT_PATH = path.join(EVALS_DIR, "checkpoint.json");
const RESULTS_PATH = path.join(EVALS_DIR, "results.json");

function loadCheckpoint(fresh: boolean): CheckpointFile {
  if (fresh || !fs.existsSync(CHECKPOINT_PATH)) {
    return { updatedAt: new Date().toISOString(), cases: {} };
  }
  try {
    const raw = JSON.parse(fs.readFileSync(CHECKPOINT_PATH, "utf8")) as CheckpointFile;
    return {
      updatedAt: raw.updatedAt ?? new Date().toISOString(),
      cases: raw.cases ?? {},
    };
  } catch {
    return { updatedAt: new Date().toISOString(), cases: {} };
  }
}

function saveCheckpoint(cp: CheckpointFile): void {
  cp.updatedAt = new Date().toISOString();
  fs.mkdirSync(EVALS_DIR, { recursive: true });
  fs.writeFileSync(CHECKPOINT_PATH, JSON.stringify(cp, null, 2), "utf8");
}

function scoreDraftQuality(
  body: string,
  expectedCategory: EmailCategory,
  hasLearnedRule: boolean
): number {
  let score = 0.5;
  if (body.length >= 80) score += 0.15;
  if (/thank you|thanks|hi |hello/i.test(body)) score += 0.1;
  if (/next step|let us know|happy to|follow up|admin|settings|specialist/i.test(body)) {
    score += 0.15;
  }
  if (expectedCategory === "refund" && /refund|billing|cancel/i.test(body)) {
    score += 0.05;
  }
  if (hasLearnedRule && /next step|dashboard|team|specialist/i.test(body)) {
    score += 0.05;
  }
  return Math.min(1, Number(score.toFixed(3)));
}

async function runModelEval(params: {
  dataset: DatasetEmail[];
  classifyModel: string;
  draftModel: string;
  phase: "before_learning" | "after_learning";
  addLearningRule: boolean;
  checkpoint: CheckpointFile;
}): Promise<{ metrics: TierMetrics; cases: EvalCaseResult[] }> {
  const config = getConfig();
  const db = new InboxDatabase(":memory:");
  const task1 = new Task1Client({
    baseUrl: config.task1ApiUrl,
    mockMode: config.mockTask1,
  });
  const llm = new LlmClient(config, db);
  const agent = new InboxAgent(config, db, task1, llm);

  if (params.addLearningRule) {
    db.addLearningVersion({
      category: null,
      rule_text:
        "Keep replies concise, cite exact Admin navigation paths, and end with a clear next step.",
      edit_summary: "Added clarity + next-step preference",
      source_email_id: null,
    });
  }

  const caseResults: EvalCaseResult[] = [];
  const label = `${params.phase} | ${params.classifyModel} -> ${params.draftModel}`;

  for (let idx = 0; idx < params.dataset.length; idx++) {
    const item = params.dataset[idx]!;
    const key = `${params.phase}::${params.classifyModel}::${params.draftModel}::${item.id}`;

    const cachedCase = params.checkpoint.cases[key];
    if (cachedCase && cachedCase.error === null) {
      caseResults.push(cachedCase);
      continue;
    }

    const emailId = `${params.phase}_${params.draftModel}_${item.id}`;
    db.insertEmail({
      id: emailId,
      from_name: item.from_name,
      from_email: item.from_email,
      subject: item.subject,
      body: item.body,
    });

    try {
      const res = await agent.processEmail(emailId, {
        classifyModel: params.classifyModel,
        draftModel: params.draftModel,
        bypassCache: true,
      });

      const predicted = res.email.category;
      const caseResult: EvalCaseResult = {
        key,
        emailId: item.id,
        expectedCategory: item.expected_category,
        predictedCategory: predicted,
        categoryCorrect: predicted === item.expected_category,
        qualityScore: scoreDraftQuality(
          res.email.draft_body ?? "",
          item.expected_category,
          params.addLearningRule
        ),
        costUsd: res.email.cost_usd,
        latencyMs: res.email.latency_ms,
        task1Confident: res.email.task1_confident,
        error: null,
      };
      params.checkpoint.cases[key] = caseResult;
      saveCheckpoint(params.checkpoint);
      caseResults.push(caseResult);
      console.log(
        `[${label}] (${idx + 1}/${params.dataset.length}) ${item.id}: ${
          caseResult.categoryCorrect ? "OK" : "MISS"
        } (${predicted}) | ${caseResult.latencyMs}ms`
      );
    } catch (err) {
      const errMsg = err instanceof Error ? err.message : String(err);
      const caseResult: EvalCaseResult = {
        key,
        emailId: item.id,
        expectedCategory: item.expected_category,
        predictedCategory: null,
        categoryCorrect: false,
        qualityScore: 0,
        costUsd: 0,
        latencyMs: 0,
        task1Confident: null,
        error: errMsg,
      };
      params.checkpoint.cases[key] = caseResult;
      saveCheckpoint(params.checkpoint);
      caseResults.push(caseResult);
      console.error(
        `[${label}] (${idx + 1}/${params.dataset.length}) ${item.id} ERROR: ${errMsg}`
      );
    }

    if (!config.mockLlm) {
      const paceMs = Number(process.env.EVAL_PACE_MS ?? "2500");
      if (Number.isFinite(paceMs) && paceMs > 0) {
        await new Promise((r) => setTimeout(r, paceMs));
      }
    }
  }

  db.close();

  const total = caseResults.length;
  const completedCases = caseResults.filter((c) => c.error === null);
  const completed = completedCases.length;
  const correctCategory = completedCases.filter((c) => c.categoryCorrect).length;
  const qualitySum = completedCases.reduce((s, c) => s + c.qualityScore, 0);
  const totalCostUsd = completedCases.reduce((s, c) => s + c.costUsd, 0);
  const latencySum = completedCases.reduce((s, c) => s + c.latencyMs, 0);

  return {
    metrics: {
      model: `${params.classifyModel} -> ${params.draftModel}`,
      phase: params.phase,
      total,
      completed,
      errors: total - completed,
      correctCategory,
      accuracyPct: completed > 0 ? Number(((correctCategory / completed) * 100).toFixed(1)) : 0,
      avgQualityScore: completed > 0 ? Number((qualitySum / completed).toFixed(3)) : 0,
      totalCostUsd: Number(totalCostUsd.toFixed(6)),
      avgLatencyMs: completed > 0 ? Math.round(latencySum / completed) : 0,
    },
    cases: caseResults,
  };
}

export async function runAllEvals(options?: {
  fresh?: boolean;
}): Promise<{ summary: TierMetrics[]; cases: EvalCaseResult[] }> {
  const datasetPath = path.join(PATHS.dataDir, "emails.json");
  const fullDataset = JSON.parse(
    fs.readFileSync(datasetPath, "utf8")
  ) as DatasetEmail[];

  // 30 balanced emails (5 per category)
  const evalSet: DatasetEmail[] = [];
  for (const cat of EMAIL_CATEGORIES) {
    const matches = fullDataset
      .filter((e) => e.expected_category === cat)
      .slice(0, 5);
    evalSet.push(...matches);
  }

  const config = getConfig();
  const fastModel = config.defaultFastModel;
  const strongModel = config.defaultStrongModel;
  const checkpoint = loadCheckpoint(
    options?.fresh ??
      (process.argv.includes("--fresh") || process.env.EVAL_FRESH === "true")
  );

  const runs = [
    {
      classifyModel: fastModel,
      draftModel: fastModel,
      phase: "before_learning" as const,
      addLearningRule: false,
    },
    {
      classifyModel: fastModel,
      draftModel: strongModel,
      phase: "before_learning" as const,
      addLearningRule: false,
    },
    {
      classifyModel: fastModel,
      draftModel: strongModel,
      phase: "after_learning" as const,
      addLearningRule: true,
    },
  ];

  const summary: TierMetrics[] = [];
  const allCases: EvalCaseResult[] = [];

  for (const run of runs) {
    const res = await runModelEval({
      dataset: evalSet,
      ...run,
      checkpoint,
    });
    summary.push(res.metrics);
    allCases.push(...res.cases);
  }

  const report = {
    generatedAt: new Date().toISOString(),
    mockLlm: config.mockLlm,
    mockTask1: config.mockTask1,
    llmProvider: config.llmProvider,
    task1ApiUrl: config.task1ApiUrl,
    datasetSize: evalSet.length,
    summary,
    cases: allCases,
  };

  fs.mkdirSync(EVALS_DIR, { recursive: true });
  fs.writeFileSync(RESULTS_PATH, JSON.stringify(report, null, 2), "utf8");

  return { summary, cases: allCases };
}

const isDirectRun =
  process.argv[1] !== undefined &&
  import.meta.url === pathToFileURL(process.argv[1]).href;

if (isDirectRun) {
  runAllEvals()
    .then(({ summary }) => {
      console.log("\n=== Task 2 Inbox Agent Evals (30 balanced emails) ===");
      console.table(summary);
      console.log(`Saved full report to ${RESULTS_PATH}`);
    })
    .catch((err) => {
      console.error("Eval run failed:", err);
      process.exit(1);
    });
}
