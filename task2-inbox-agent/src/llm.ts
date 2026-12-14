/**
 * LLM access: Claude via the Anthropic SDK, with a deterministic mock so
 * tests and demos run without a key. Every call logs tokens + cost.
 */
import Anthropic from "@anthropic-ai/sdk";
import { config, costUsd } from "./config.js";

export interface LlmUsage {
  model: string;
  inputTokens: number;
  outputTokens: number;
  costUsd: number;
  latencyMs: number;
  mocked: boolean;
}

export interface LlmJsonResult<T> {
  data: T;
  usage: LlmUsage;
}

const usageLog: LlmUsage[] = [];

export function getUsageLog(): readonly LlmUsage[] {
  return usageLog;
}

export function resetUsageLog(): void {
  usageLog.length = 0;
}

export async function llmJson<T>(args: {
  system: string;
  user: string;
  model: string;
  mock: (system: string, user: string) => T;
  maxTokens?: number;
}): Promise<LlmJsonResult<T>> {
  const started = Date.now();
  if (config.mockLlm) {
    const data = args.mock(args.system, args.user);
    const usage: LlmUsage = {
      model: "mock",
      inputTokens: Math.ceil(args.user.length / 4),
      outputTokens: Math.ceil(JSON.stringify(data).length / 4),
      costUsd: 0,
      latencyMs: Date.now() - started,
      mocked: true,
    };
    usageLog.push(usage);
    return { data, usage };
  }

  const client = new Anthropic({ apiKey: config.anthropicApiKey });
  let lastErr: Error | null = null;
  for (let attempt = 0; attempt <= 2; attempt++) {
    try {
      const resp = await client.messages.create({
        model: args.model,
        max_tokens: args.maxTokens ?? 1500,
        system: args.system,
        messages: [{ role: "user", content: args.user }],
      });
      const text = resp.content
        .filter((b): b is Anthropic.TextBlock => b.type === "text")
        .map((b) => b.text)
        .join("");
      const usage: LlmUsage = {
        model: args.model,
        inputTokens: resp.usage.input_tokens,
        outputTokens: resp.usage.output_tokens,
        costUsd: costUsd(
          args.model,
          resp.usage.input_tokens,
          resp.usage.output_tokens,
        ),
        latencyMs: Date.now() - started,
        mocked: false,
      };
      usageLog.push(usage);
      return { data: extractJson<T>(text), usage };
    } catch (err) {
      lastErr = err as Error;
      const retryable = /429|529|500|503|overloaded|rate/i.test(lastErr.message);
      if (!retryable || attempt === 2) break;
      await new Promise((r) => setTimeout(r, 2 ** attempt * 400));
    }
  }
  throw new Error(`LLM failed after retries: ${lastErr?.message}`);
}

export function extractJson<T>(text: string): T {
  const fenced = text.match(/```(?:json)?\s*([\s\S]*?)```/);
  const candidate = fenced ? fenced[1]!.trim() : text.trim();
  try {
    return JSON.parse(candidate) as T;
  } catch {
    const start = candidate.indexOf("{");
    const end = candidate.lastIndexOf("}");
    if (start >= 0 && end > start) {
      return JSON.parse(candidate.slice(start, end + 1)) as T;
    }
    throw new Error(`No JSON in model output: ${candidate.slice(0, 160)}`);
  }
}
