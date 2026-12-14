/**
 * Human review actions: approve / edit / reject / escalate.
 * Every outcome is recorded with prompt version + model and feeds the
 * autonomy engine. "Sent" is simulated (no real email provider) — the
 * finalText we store is what WOULD be sent. Documented in README.
 */
import { PROMPT_VERSION } from "./config.js";
import { recordReview, shouldAutoSend } from "./feedback/autonomy.js";
import { isUnedited, store } from "./feedback/store.js";
import type {
  ProcessedEmail,
  ReviewAction,
  ReviewInput,
  ReviewRecord,
} from "./types.js";

export class ReviewError extends Error {
  constructor(message: string, readonly status = 400) {
    super(message);
    this.name = "ReviewError";
  }
}

export async function applyReview(
  emailId: string,
  input: ReviewInput,
): Promise<{ record: ProcessedEmail; review: ReviewRecord }> {
  const record = await store.getEmail(emailId);
  if (!record) throw new ReviewError("email not found", 404);
  if (!record.draft) throw new ReviewError("email has no draft yet", 409);
  if (record.review) {
    // Duplicate-send protection: one completed review per email.
    throw new ReviewError("email already reviewed", 409);
  }

  const draftText = record.draft.reply;
  const finalText =
    input.action === "approve"
      ? draftText
      : (input.finalText ?? draftText);

  if (input.action === "edit" && !input.finalText?.trim()) {
    throw new ReviewError("edit requires finalText");
  }
  if (input.action === "edit" && isUnedited(draftText, input.finalText!)) {
    throw new ReviewError(
      "edit action but finalText equals draft — use approve instead",
    );
  }

  const review: ReviewRecord = {
    emailId,
    action: input.action,
    draftText,
    finalText,
    reason: input.reason ?? "",
    reviewedBy: input.reviewedBy ?? "reviewer",
    reviewedAt: new Date().toISOString(),
    wasUnedited: isUnedited(draftText, finalText),
    promptVersion: PROMPT_VERSION,
    model: record.draft.model,
    category: record.draft.category,
  };

  const status =
    input.action === "approve"
      ? review.wasUnedited
        ? "approved"
        : "edited" // approve with whitespace-only change still counts unedited
      : input.action === "edit"
        ? "edited"
        : input.action === "reject"
          ? "rejected"
          : "escalated";

  record.status = status;
  record.review = review;

  await store.addReview(review);
  await store.upsertEmail(record);
  recordReview(review); // feeds the 20-consecutive autonomy engine

  return { record, review };
}

/** Should this draft skip human review? Central autonomy gate. */
export function autoSendDecision(record: ProcessedEmail): boolean {
  if (!record.draft || !record.classification) return false;
  return shouldAutoSend(record.draft.category, record.draft.risk);
}
