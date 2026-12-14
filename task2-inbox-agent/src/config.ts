/** Environment-driven configuration. Secrets never hard-coded. */
export const config = {
  port: Number(process.env.PORT ?? 3000),
  // 127.0.0.1 not "localhost": IPv6 ::1 resolution can hang when the
  // service binds IPv4 only (observed multi-second health-check delays).
  knowledgeBaseUrl:
    process.env.KNOWLEDGE_BRAIN_URL ?? "http://127.0.0.1:8000",
  knowledgeApiKey: process.env.KNOWLEDGE_BRAIN_API_KEY ?? "",
  anthropicApiKey: process.env.ANTHROPIC_API_KEY ?? "",
  /** Model routing: cheap model for classification, capable for drafting. */
  classifyModel: process.env.INBOX_CLASSIFY_MODEL ?? "claude-haiku-4-5",
  draftModel: process.env.INBOX_DRAFT_MODEL ?? "claude-sonnet-4-5",
  mockLlm:
    (process.env.INBOX_MOCK_LLM ?? "") !== "" ||
    !process.env.ANTHROPIC_API_KEY,
  knowledgeTimeoutMs: Number(process.env.KNOWLEDGE_TIMEOUT_MS ?? 15_000),
  knowledgeRetries: Number(process.env.KNOWLEDGE_RETRIES ?? 2),
  storePath:
    process.env.INBOX_STORE_PATH ??
    new URL("../data/store.json", import.meta.url).pathname,
  datasetPath:
    process.env.INBOX_DATASET_PATH ??
    new URL("../data/emails.json", import.meta.url).pathname,
  autonomyThreshold: Number(process.env.AUTO_SEND_THRESHOLD ?? 20),
  /** USD per MTok for cost reporting (keep in sync with EVALS.md). */
  pricing: {
    "claude-haiku-4-5": { input: 1.0, output: 5.0 },
    "claude-sonnet-4-5": { input: 3.0, output: 15.0 },
    mock: { input: 0, output: 0 },
  } as Record<string, { input: number; output: number }>,
};

export function costUsd(
  model: string,
  inputTokens: number,
  outputTokens: number,
): number {
  const p = config.pricing[model];
  if (!p) return 0;
  return (inputTokens * p.input + outputTokens * p.output) / 1_000_000;
}

export const PROMPT_VERSION = "v1.2.0";
