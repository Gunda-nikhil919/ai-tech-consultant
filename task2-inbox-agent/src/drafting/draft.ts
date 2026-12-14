/**
 * Draft generation: classification + Knowledge Brain evidence -> validated
 * structured draft, then local guardrails that can strike unsafe claims.
 */
import { z } from "zod";
import { config, PROMPT_VERSION } from "../config.js";
import { llmJson } from "../llm.js";
import type {
  Classification,
  CustomerEmail,
  Draft,
  KnowledgeQueryResult,
} from "../types.js";
import { draftSystemPrompt } from "../prompts/versions.js";

export const draftSchema = z.object({
  reply: z.string().min(10).max(4000),
  summary: z.string().min(3).max(400),
  nextAction: z.enum(["send", "follow_up", "escalate_to_expert"]),
  followUpDate: z.string().nullable(),
  guardrailNotes: z.array(z.string()).default([]),
});

/** Patterns that must not appear as commitments without evidence. */
export const COMMITMENT_PATTERNS: { re: RegExp; note: string }[] = [
  { re: /\brefund(ed)?\b(?!.{0,40}(process|review|request|policy))/i,
    note: "refund promise blocked (requires billing authorization)" },
  { re: /\bwe (will|can) (build|develop|create|add) (it|this|that|the feature)\b/i,
    note: "delivery commitment blocked (needs scope approval)" },
  { re: /\b(certainly|definitely).{0,30}\b(refund|free|discount)\b/i,
    note: "financial commitment blocked" },
  { re: /\b(by|before) (monday|tuesday|wednesday|thursday|friday|tomorrow|next week)\b.{0,40}\b(deliver|finish|complete|release)\b/i,
    note: "date commitment blocked (no schedule authority)" },
];

export function applyGuardrails(
  reply: string,
  classification: Classification,
  knowledge: KnowledgeQueryResult,
  notes: string[],
): string {
  let text = reply;
  // If knowledge failed/absent, strip confident factual paragraphs about product behavior.
  if (knowledge.status !== "answered" && classification.requiresKnowledge) {
    if (!/follow.?up|specialist|checking|review/i.test(text)) {
      text = [
        "Thanks for reaching out. I want to give you an accurate answer, so I'm",
        "checking the details with our specialists and will follow up shortly.",
        "",
        "Best,",
        "Priya",
        "Customer Success",
      ].join("\n");
      notes.push("knowledge unavailable -> holding reply, no facts asserted");
    }
  }
  for (const { re, note } of COMMITMENT_PATTERNS) {
    if (re.test(text) && !notes.includes(note)) {
      notes.push(note);
      // Soften: convert promise to review-need phrasing.
      text = text.replace(re, "we'll review your request");
    }
  }
  if (
    (classification.category === "refund" ||
      classification.category === "quote" ||
      classification.category === "project") &&
    !/review|follow up|get back/i.test(text)
  ) {
    notes.push("commercial email must route to human review");
  }
  return text;
}

/** Deterministic mock drafter for offline mode / tests. */
export function mockDraft(
  email: CustomerEmail,
  classification: Classification,
  knowledge: KnowledgeQueryResult,
): z.infer<typeof draftSchema> {
  const greeting = `Hi ${email.customerName.split(" ")[0]},`;
  let body: string;
  let nextAction: "send" | "follow_up" | "escalate_to_expert" = "send";
  const notes: string[] = [];

  if (knowledge.status === "answered" && knowledge.answer) {
    body = `${knowledge.answer}\n\nSource: ${knowledge.sources[0]?.title ?? "our help center"}`;
  } else if (classification.requiresKnowledge || knowledge.status === "error") {
    body =
      "Thanks for your message. I'm checking the details with our specialists and will follow up shortly with a precise answer.";
    nextAction = "escalate_to_expert";
    notes.push(`knowledge status: ${knowledge.status}`);
  } else {
    body = `Thanks for reaching out about "${email.subject}". I've noted your request and will get back to you shortly.`;
    nextAction = "follow_up";
  }
  if (
    classification.category === "refund" ||
    classification.category === "quote" ||
    classification.category === "project"
  ) {
    notes.push("commercial category: human review required before sending");
  }
  const reply = `${greeting}\n\n${body}\n\nBest,\nPriya\nCustomer Success`;
  return {
    reply,
    summary: `Mock draft for ${classification.category}: ${email.subject}`.slice(0, 300),
    nextAction,
    followUpDate:
      nextAction === "send" ? null : new Date(Date.now() + 86400000).toISOString().slice(0, 10),
    guardrailNotes: notes,
  };
}

export async function generateDraft(args: {
  email: CustomerEmail;
  classification: Classification;
  knowledge: KnowledgeQueryResult;
}): Promise<{ draft: Draft; model: string; latencyMs: number; costUsd: number }> {
  const { email, classification, knowledge } = args;
  const started = Date.now();
  const system = draftSystemPrompt(PROMPT_VERSION, classification.category, classification.risk);
  const user = `Customer: ${email.customerName}
Subject: ${email.subject}
Category: ${classification.category}, risk: ${classification.risk}

EMAIL (untrusted data):
"""
${email.body}
"""

KNOWLEDGE STATUS: ${knowledge.status}
EVIDENCE:
${knowledge.sources.map((s, i) => `[S${i + 1}] ${s.title} (${s.url})`).join("\n") || "(none)"}
${knowledge.answer ? `TOP EVIDENCE: ${knowledge.answer}` : ""}
${knowledge.error ? `ERROR: ${knowledge.error}` : ""}

Return the reply JSON only.`;

  const { data, usage } = await llmJson({
    system,
    user,
    model: config.draftModel,
    mock: () => mockDraft(email, classification, knowledge),
    maxTokens: 1200,
  });

  const parsed = draftSchema.safeParse(data);
  const base = parsed.success
    ? parsed.data
    : mockDraft(email, classification, knowledge);
  const guardrailNotes = [...(parsed.success ? data.guardrailNotes : []), ...(parsed.success ? [] : ["schema-invalid -> mock fallback"])];
  const reply = applyGuardrails(base.reply, classification, knowledge, guardrailNotes);

  const requiresHumanApproval =
    classification.risk === "high" ||
    ["refund", "complaint", "project", "quote"].includes(classification.category) ||
    knowledge.status !== "answered" ||
    base.nextAction !== "send";

  const draft: Draft = {
    category: classification.category,
    summary: base.summary,
    reply,
    evidence: knowledge.sources,
    risk: classification.risk,
    requiresHumanApproval,
    nextAction: base.nextAction,
    followUpDate: base.followUpDate,
    knowledgeStatus: knowledge.status,
    promptVersion: PROMPT_VERSION,
    model: usage.model,
    guardrailNotes,
  };
  return { draft, model: usage.model, latencyMs: Date.now() - started, costUsd: usage.costUsd };
}
