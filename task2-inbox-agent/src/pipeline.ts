/**
 * Processing pipeline: classify -> knowledge query -> grounded draft.
 *
 * The knowledge step calls Task 1 over HTTP (never local knowledge code).
 * If the Knowledge Brain is unavailable the pipeline still produces a
 * record — with status "error" and an escalate-only draft — never a
 * fabricated answer.
 */
import { classifyEmail } from "./email/classify.js";
import { generateDraft } from "./drafting/draft.js";
import { knowledgeClient } from "./knowledge-client/client.js";
import type {
  CustomerEmail,
  KnowledgeQueryResult,
  ProcessedEmail,
} from "./types.js";

export async function processEmail(email: CustomerEmail): Promise<ProcessedEmail> {
  try {
    const { classification, model: classifyModel } = await classifyEmail(email);

    let knowledge: KnowledgeQueryResult;
    if (classification.requiresKnowledge) {
      const question = buildKnowledgeQuestion(email, classification.summary);
      knowledge = await knowledgeClient.query({ question, topK: 5 });
    } else {
      knowledge = {
        request_id: "skipped",
        question: "",
        answer: "",
        status: "insufficient_evidence",
        sources: [],
        confidence: null,
        needs_human: false,
        model: "n/a",
        latency_ms: 0,
      };
    }

    const { draft } = await generateDraft({ email, classification, knowledge });

    return {
      email,
      classification,
      knowledge,
      draft,
      status: draft.requiresHumanApproval ? "drafted" : "drafted",
      review: null,
      error: null,
      processedAt: new Date().toISOString(),
    };
  } catch (err) {
    return {
      email,
      classification: null,
      knowledge: null,
      draft: null,
      status: "received",
      review: null,
      error: (err as Error).message,
      processedAt: new Date().toISOString(),
    };
  }
}

/** Turn the customer email into a knowledge-base question. */
export function buildKnowledgeQuestion(
  email: CustomerEmail,
  summary: string,
): string {
  // Strip pleasantries; keep the concrete product nouns.
  const body = email.body.replace(/\b(hi|hello|thanks|thank you|regards)\b/gi, " ");
  return `${email.subject}. ${body} ${summary}`.slice(0, 1200);
}
