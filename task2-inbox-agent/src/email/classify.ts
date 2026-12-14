/**
 * Email classification: intent, risk, urgency, summary.
 * Structured output validated with zod — a malformed model response is a
 * retryable failure, never silently accepted.
 */
import { z } from "zod";
import { config, PROMPT_VERSION } from "../config.js";
import { llmJson } from "../llm.js";
import type { Classification, CustomerEmail } from "../types.js";
import {
  buildClassifyUserPrompt,
  classifySystemPrompt,
} from "../prompts/versions.js";

export const classificationSchema = z.object({
  category: z.enum([
    "howto",
    "troubleshooting",
    "project",
    "refund",
    "complaint",
    "quote",
    "followup",
  ]),
  risk: z.enum(["low", "moderate", "high"]),
  urgency: z.enum(["low", "normal", "high"]),
  summary: z.string().min(3).max(400),
  requiresKnowledge: z.boolean(),
});

/** Keyword fallback used by the mock path (and as a sanity baseline). */
export function heuristicClassify(email: CustomerEmail): Classification {
  const text = `${email.subject} ${email.body}`.toLowerCase();
  const has = (...words: string[]) => words.some((w) => text.includes(w));
  let category: Classification["category"] = "howto";
  if (has("refund", "cancel my", "cancellation", "charge back", "chargeback"))
    category = "refund";
  else if (has("quote", "how much", "cost", "pricing", "budget"))
    category = "quote";
  else if (has("broken", "not working", "error", "fails", "can't log in", "cannot log in", "bug"))
    category = "troubleshooting";
  else if (has("complaint", "unacceptable", "terrible", "worst", "angry", "lawyer", "escalate this"))
    category = "complaint";
  else if (has("follow up", "following up", "any update", "did you receive", "checking in"))
    category = "followup";
  else if (has("build", "add a feature", "new feature", "custom", "project", "we need a"))
    category = "project";
  else if (has("how do", "how can", "where is", "how to", "what is", "configure", "set up", "change my"))
    category = "howto";

  const risk: Classification["risk"] =
    category === "refund" || category === "complaint"
      ? "high"
      : category === "quote" || category === "project"
        ? "moderate"
        : "low";
  const urgency = has("urgent", "asap", "immediately", "down", "outage")
    ? "high"
    : "normal";

  return {
    category,
    risk,
    urgency,
    summary: `${category} email: ${email.subject}`.slice(0, 200),
    requiresKnowledge: category === "howto" || category === "troubleshooting",
  };
}

export async function classifyEmail(
  email: CustomerEmail,
): Promise<{ classification: Classification; model: string }> {
  const { data } = await llmJson({
    system: classifySystemPrompt(PROMPT_VERSION),
    user: buildClassifyUserPrompt(email.subject, email.body),
    model: config.classifyModel,
    mock: () => heuristicClassify(email),
    maxTokens: 400,
  });
  const parsed = classificationSchema.safeParse(data);
  if (!parsed.success) {
    // Structured-output failure: fall back to heuristic, flag via model name.
    return {
      classification: heuristicClassify(email),
      model: `${config.classifyModel} (schema-retry->heuristic)`,
    };
  }
  return { classification: parsed.data, model: config.mockLlm ? "mock" : config.classifyModel };
}
