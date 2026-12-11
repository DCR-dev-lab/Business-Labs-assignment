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

interface TierMetrics {
  model: string;
  phase: "before_learning" | "after_learning";
  total: number;
  correctCategory: number;
  accuracyPct: number;
  avgQualityScore: number;
  totalCostUsd: number;
  avgLatencyMs: number;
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
  if (hasLearnedRule && /next step|dashboard|team/i.test(body)) {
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
}): Promise<TierMetrics> {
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

  let correctCategory = 0;
  let qualitySum = 0;
  let totalCostUsd = 0;
  let latencySum = 0;

  for (const item of params.dataset) {
    db.insertEmail({
      id: `${params.phase}_${params.draftModel}_${item.id}`,
      from_name: item.from_name,
      from_email: item.from_email,
      subject: item.subject,
      body: item.body,
    });

    const res = await agent.processEmail(
      `${params.phase}_${params.draftModel}_${item.id}`,
      {
        classifyModel: params.classifyModel,
        draftModel: params.draftModel,
        bypassCache: true,
      }
    );

    if (res.email.category === item.expected_category) {
      correctCategory += 1;
    }
    qualitySum += scoreDraftQuality(
      res.email.draft_body ?? "",
      item.expected_category,
      params.addLearningRule
    );
    totalCostUsd += res.email.cost_usd;
    latencySum += res.email.latency_ms;
  }

  db.close();
  const total = params.dataset.length;
  return {
    model: `${params.classifyModel} -> ${params.draftModel}`,
    phase: params.phase,
    total,
    correctCategory,
    accuracyPct: Number(((correctCategory / total) * 100).toFixed(1)),
    avgQualityScore: Number((qualitySum / total).toFixed(3)),
    totalCostUsd: Number(totalCostUsd.toFixed(6)),
    avgLatencyMs: Math.round(latencySum / total),
  };
}

export async function runAllEvals(): Promise<TierMetrics[]> {
  const datasetPath = path.join(PATHS.dataDir, "emails.json");
  const fullDataset = JSON.parse(
    fs.readFileSync(datasetPath, "utf8")
  ) as DatasetEmail[];

  // Select 30 balanced emails (5 per category)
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

  const results: TierMetrics[] = [];
  results.push(
    await runModelEval({
      dataset: evalSet,
      classifyModel: fastModel,
      draftModel: fastModel,
      phase: "before_learning",
      addLearningRule: false,
    })
  );
  results.push(
    await runModelEval({
      dataset: evalSet,
      classifyModel: fastModel,
      draftModel: strongModel,
      phase: "before_learning",
      addLearningRule: false,
    })
  );
  results.push(
    await runModelEval({
      dataset: evalSet,
      classifyModel: fastModel,
      draftModel: strongModel,
      phase: "after_learning",
      addLearningRule: true,
    })
  );

  return results;
}

const isDirectRun =
  process.argv[1] !== undefined &&
  import.meta.url === pathToFileURL(process.argv[1]).href;

if (isDirectRun) {
  runAllEvals()
    .then((results) => {
      console.log("\n=== Task 2 Inbox Agent Evals (30 balanced emails) ===");
      console.table(results);
    })
    .catch((err) => {
      console.error("Eval run failed:", err);
      process.exit(1);
    });
}
