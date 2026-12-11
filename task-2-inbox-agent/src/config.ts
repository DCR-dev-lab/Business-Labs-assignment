import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const TASK2_ROOT = path.resolve(__dirname, "..");
const REPO_ROOT = path.resolve(TASK2_ROOT, "..");

function loadEnvFile(filePath: string): void {
  if (!fs.existsSync(filePath)) return;
  const content = fs.readFileSync(filePath, "utf8");
  for (const rawLine of content.split(/\r?\n/)) {
    const line = rawLine.trim();
    if (!line || line.startsWith("#")) continue;
    const eqIdx = line.indexOf("=");
    if (eqIdx === -1) continue;
    const key = line.slice(0, eqIdx).trim();
    let val = line.slice(eqIdx + 1).trim();
    if (
      (val.startsWith('"') && val.endsWith('"')) ||
      (val.startsWith("'") && val.endsWith("'"))
    ) {
      val = val.slice(1, -1);
    }
    if (process.env[key] === undefined) {
      process.env[key] = val;
    }
  }
}

loadEnvFile(path.join(TASK2_ROOT, ".env"));
loadEnvFile(path.join(REPO_ROOT, ".env"));

export interface AppConfig {
  port: number;
  task1ApiUrl: string;
  llmProvider: "gemini" | "anthropic";
  geminiApiKey: string;
  anthropicApiKey: string;
  mockLlm: boolean;
  mockTask1: boolean;
  dbPath: string;
  autoSendThreshold: number;
  defaultFastModel: string;
  defaultStrongModel: string;
}

export function getConfig(): AppConfig {
  const providerRaw = (process.env.LLM_PROVIDER ?? "gemini").toLowerCase();
  const llmProvider: "gemini" | "anthropic" =
    providerRaw === "anthropic" ? "anthropic" : "gemini";

  const port = Number(process.env.TASK2_PORT ?? "3002");
  const defaultFastModel =
    llmProvider === "anthropic"
      ? "claude-3-5-haiku-latest"
      : "gemini-3.5-flash-lite";
  const defaultStrongModel =
    llmProvider === "anthropic"
      ? "claude-sonnet-4-5"
      : "gemini-3.6-flash";

  return {
    port: Number.isFinite(port) && port > 0 ? port : 3002,
    task1ApiUrl: (process.env.TASK1_API_URL ?? "http://localhost:8001").replace(
      /\/+$/,
      ""
    ),
    llmProvider,
    geminiApiKey: process.env.GEMINI_API_KEY ?? "",
    anthropicApiKey: process.env.ANTHROPIC_API_KEY ?? "",
    mockLlm: process.env.MOCK_LLM === "true",
    mockTask1: process.env.MOCK_TASK1 === "true",
    dbPath:
      process.env.TASK2_DB_PATH ??
      path.join(TASK2_ROOT, "data", "inbox_agent.sqlite"),
    autoSendThreshold: 20,
    defaultFastModel,
    defaultStrongModel,
  };
}

export const PATHS = {
  task2Root: TASK2_ROOT,
  publicDir: path.join(TASK2_ROOT, "public"),
  dataDir: path.join(TASK2_ROOT, "data"),
};
