/**
 * End-to-end typed contracts for the Inbox Agent.
 * Everything crossing a boundary (API, LLM, store) is typed here first.
 */

export const EMAIL_CATEGORIES = [
  "howto",
  "troubleshooting",
  "project",
  "refund",
  "complaint",
  "quote",
  "followup",
] as const;
export type EmailCategory = (typeof EMAIL_CATEGORIES)[number];

export const RISK_LEVELS = ["low", "moderate", "high"] as const;
export type RiskLevel = (typeof RISK_LEVELS)[number];

/** Categories that must NEVER auto-send, no matter how many approvals. */
export const HIGH_RISK_CATEGORIES: readonly EmailCategory[] = [
  "refund",
  "complaint",
  "project",
  "quote",
];

export type EmailStatus =
  | "received"
  | "processing"
  | "drafted"
  | "approved" // sent as drafted (no edit)
  | "edited" // human changed the draft before sending
  | "rejected" // human wrote their own reply / discarded draft
  | "escalated"; // needs expert help

export interface CustomerEmail {
  id: string;
  from: string;
  customerName: string;
  subject: string;
  body: string;
  receivedAt: string;
  /** Ground-truth labels for evals (from the authored dataset). */
  expectedCategory?: EmailCategory;
  expectedRisk?: RiskLevel;
  knowledgeHint?: string | null;
  /** "dev" emails drive prompt tuning; "holdout" only runs in final evals. */
  split?: "dev" | "holdout";
}

export interface Classification {
  category: EmailCategory;
  risk: RiskLevel;
  urgency: "low" | "normal" | "high";
  summary: string;
  requiresKnowledge: boolean;
}

/** Shape returned by Knowledge Brain POST /query (Task 1 contract). */
export interface KnowledgeSource {
  title: string;
  url: string;
  relevance: number;
  heading?: string;
}
export interface KnowledgeQueryResult {
  request_id: string;
  question: string;
  answer: string;
  status: "answered" | "insufficient_evidence" | "error";
  sources: KnowledgeSource[];
  images?: { image_url: string; description: string }[];
  confidence: number | null;
  needs_human: boolean;
  model: string;
  latency_ms: number;
  error?: string | null;
}

export interface Draft {
  category: EmailCategory;
  summary: string;
  reply: string;
  evidence: KnowledgeSource[];
  risk: RiskLevel;
  requiresHumanApproval: boolean;
  nextAction: string;
  followUpDate: string | null;
  knowledgeStatus: KnowledgeQueryResult["status"];
  promptVersion: string;
  model: string;
  /** Set when guardrails block a claim (e.g. unauthorized refund promise). */
  guardrailNotes: string[];
}

export type ReviewAction = "approve" | "edit" | "reject" | "escalate";

export interface ReviewInput {
  action: ReviewAction;
  /** Final text actually sent (for edit/approve/reject). */
  finalText?: string;
  reason?: string;
  reviewedBy?: string;
}

export interface ReviewRecord {
  emailId: string;
  action: ReviewAction;
  draftText: string;
  finalText: string;
  reason: string;
  reviewedBy: string;
  reviewedAt: string;
  /** Documented comparison rule: NFC-normalized, trimmed, whitespace-collapsed. */
  wasUnedited: boolean;
  promptVersion: string;
  model: string;
  category: EmailCategory;
}

export interface FeedbackRecord {
  email: CustomerEmail;
  classification: Classification;
  draft: Draft;
  review: ReviewRecord;
}

export type AutonomyState =
  | "none" // not enough data
  | "counting" // accumulating consecutive unedited sends
  | "eligible" // 20 consecutive reached, waiting for admin enable
  | "auto_enabled" // actively auto-sending low-risk drafts
  | "suspended"; // quality dropped -> autonomy revoked

export interface AutonomyStatus {
  category: EmailCategory;
  state: AutonomyState;
  consecutiveUnedited: number;
  threshold: number;
  lastEditedAt: string | null;
  suspensionReason: string | null;
  autoSentCount: number;
  /** Hard gate: high-risk categories can never leave 'counting'. */
  safetyBlocked: boolean;
}

export interface ProcessedEmail {
  email: CustomerEmail;
  classification: Classification | null;
  knowledge: KnowledgeQueryResult | null;
  draft: Draft | null;
  status: EmailStatus;
  review: ReviewRecord | null;
  error: string | null;
  processedAt: string | null;
}

export interface StoreShape {
  emails: Map<string, ProcessedEmail>;
  reviews: ReviewRecord[];
  promptVersion: string;
}
