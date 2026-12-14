/**
 * Typed client for the Knowledge Brain API (Task 1).
 *
 * Rules:
 *  - never fabricate an answer when the service fails: callers get an
 *    explicit `error` result and must escalate instead of drafting
 *  - citations and uncertainty travel through unmodified
 *  - timeouts + bounded retries with backoff
 */
import { config } from "../config.js";
import type { KnowledgeQueryResult } from "../types.js";

export class KnowledgeClientError extends Error {
  constructor(
    message: string,
    readonly kind: "timeout" | "http" | "network" | "contract",
    readonly status?: number,
  ) {
    super(message);
    this.name = "KnowledgeClientError";
  }
}

export interface QueryOptions {
  question: string;
  topK?: number;
  timeoutMs?: number;
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

export class KnowledgeClient {
  constructor(
    private readonly baseUrl: string = config.knowledgeBaseUrl,
    private readonly apiKey: string = config.knowledgeApiKey,
  ) {}

  async query(opts: QueryOptions): Promise<KnowledgeQueryResult> {
    const timeoutMs = opts.timeoutMs ?? config.knowledgeTimeoutMs;
    let lastErr: KnowledgeClientError | null = null;

    for (let attempt = 0; attempt <= config.knowledgeRetries; attempt++) {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), timeoutMs);
      try {
        const res = await fetch(`${this.baseUrl}/query`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            ...(this.apiKey ? { "X-API-Key": this.apiKey } : {}),
          },
          body: JSON.stringify({
            question: opts.question,
            top_k: opts.topK ?? 6,
          }),
          signal: controller.signal,
        });
        if (!res.ok) {
          if (res.status >= 500 || res.status === 429) {
            lastErr = new KnowledgeClientError(
              `knowledge brain ${res.status}`,
              "http",
              res.status,
            );
            await sleep(2 ** attempt * 300);
            continue;
          }
          throw new KnowledgeClientError(
            `knowledge brain ${res.status}`,
            "http",
            res.status,
          );
        }
        const body = (await res.json()) as KnowledgeQueryResult;
        this.assertContract(body);
        return body;
      } catch (err) {
        if (err instanceof KnowledgeClientError) {
          if (err.kind === "http" && err.status && err.status < 500) throw err;
          lastErr = err;
        } else if ((err as Error).name === "AbortError") {
          lastErr = new KnowledgeClientError(
            `timeout after ${timeoutMs}ms`,
            "timeout",
          );
        } else {
          lastErr = new KnowledgeClientError(
            (err as Error).message,
            "network",
          );
        }
        if (attempt < config.knowledgeRetries) {
          await sleep(2 ** attempt * 300);
        }
      } finally {
        clearTimeout(timer);
      }
    }
    // Return an explicit degraded result instead of throwing: the drafter
    // must see `status: "error"` and escalate rather than invent facts.
    return {
      request_id: `local-${Date.now()}`,
      question: opts.question,
      answer: "",
      status: "error",
      sources: [],
      confidence: null,
      needs_human: true,
      model: "n/a",
      latency_ms: 0,
      error: lastErr?.message ?? "knowledge brain unreachable",
    };
  }

  async health(): Promise<boolean> {
    try {
      const res = await fetch(`${this.baseUrl}/health`, {
        signal: AbortSignal.timeout(3000),
      });
      return res.ok;
    } catch {
      return false;
    }
  }

  private assertContract(body: KnowledgeQueryResult): void {
    const required: (keyof KnowledgeQueryResult)[] = [
      "request_id",
      "answer",
      "status",
      "sources",
      "needs_human",
    ];
    for (const key of required) {
      if (!(key in body)) {
        throw new KnowledgeClientError(
          `response missing field: ${key}`,
          "contract",
        );
      }
    }
    if (!["answered", "insufficient_evidence", "error"].includes(body.status)) {
      throw new KnowledgeClientError(
        `unexpected status: ${body.status}`,
        "contract",
      );
    }
  }
}

export const knowledgeClient = new KnowledgeClient();
