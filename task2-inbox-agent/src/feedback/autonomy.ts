/**
 * The 20-consecutive-approval autonomy engine (guide Step 2.8).
 *
 * Definitions (documented, testable):
 *  - "same kind"  = one EmailCategory (howto, followup, ...)
 *  - "unchanged"  = isUnedited(draft, final): NFC + trim + whitespace-collapsed
 *                   equality between generated draft and sent text
 *  - count resets on ANY edit, reject, or escalation of that category
 *  - eligibility at 20 consecutive unedited sends -> state "eligible"
 *  - "auto_enabled" additionally requires an explicit admin enable AND the
 *    category not being safety-blocked (refund/complaint/project/quote never
 *    auto-send, regardless of count)
 *  - suspension: any complaint about an auto-sent reply, or an edit/reject
 *    streak of 3 after enabling, revokes autonomy ("suspended")
 */
import { config } from "../config.js";
import { HIGH_RISK_CATEGORIES, type AutonomyStatus, type EmailCategory, type ReviewRecord } from "../types.js";

interface CategoryState {
  consecutiveUnedited: number;
  autoSentCount: number;
  state: AutonomyStatus["state"];
  lastEditedAt: string | null;
  suspensionReason: string | null;
  enabledByAdmin: boolean;
  postEnableEdits: number;
}

const states = new Map<EmailCategory, CategoryState>();

function blank(): CategoryState {
  return {
    consecutiveUnedited: 0,
    autoSentCount: 0,
    state: "none",
    lastEditedAt: null,
    suspensionReason: null,
    enabledByAdmin: false,
    postEnableEdits: 0,
  };
}

function get(category: EmailCategory): CategoryState {
  let s = states.get(category);
  if (!s) {
    s = blank();
    states.set(category, s);
  }
  return s;
}

export const THRESHOLD = config.autonomyThreshold;

/** Feed one completed review into the engine. */
export function recordReview(review: ReviewRecord): AutonomyStatus {
  const s = get(review.category);
  const safetyBlocked = HIGH_RISK_CATEGORIES.includes(review.category);

  if (review.action === "approve" && review.wasUnedited) {
    s.consecutiveUnedited += 1;
    if (s.state === "auto_enabled") {
      s.autoSentCount += 1;
      s.postEnableEdits = 0;
    } else if (s.state !== "suspended") {
      // none/counting/eligible -> advance; safety-blocked stays counting
      s.state =
        s.consecutiveUnedited >= THRESHOLD && !safetyBlocked
          ? "eligible"
          : "counting";
    }
    // suspended stays suspended until an admin re-enables it
  } else {
    // edit / reject / escalation breaks the streak.
    s.consecutiveUnedited = 0;
    s.lastEditedAt = review.reviewedAt;
    if (s.state === "suspended") {
      // stays suspended; only admin action revives it
    } else if (s.enabledByAdmin) {
      // Editing after autonomy was granted erodes trust: pause immediately,
      // suspend after 3 such edits (post-enable window never resets except
      // by a clean auto-sent run above).
      s.postEnableEdits += 1;
      if (s.postEnableEdits >= 3) {
        s.state = "suspended";
        s.suspensionReason = `${s.postEnableEdits} edited/rejected drafts after autonomy enable`;
        s.enabledByAdmin = false;
      } else {
        s.state = "counting";
        s.suspensionReason = `post-enable edit #${s.postEnableEdits}`;
      }
    } else {
      s.state = "counting";
    }
  }
  return statusFor(review.category);
}

/** Admin actions. */
export function enableAutonomy(category: EmailCategory): AutonomyStatus {
  const s = get(category);
  if (HIGH_RISK_CATEGORIES.includes(category)) {
    throw new Error(
      `${category} is safety-blocked: financial/reputation risk never auto-sends`,
    );
  }
  if (s.consecutiveUnedited < THRESHOLD) {
    throw new Error(
      `only ${s.consecutiveUnedited}/${THRESHOLD} consecutive unedited sends`,
    );
  }
  s.enabledByAdmin = true;
  s.state = "auto_enabled";
  s.postEnableEdits = 0;
  s.suspensionReason = null;
  return statusFor(category);
}

export function disableAutonomy(category: EmailCategory): AutonomyStatus {
  const s = get(category);
  s.enabledByAdmin = false;
  s.state = s.consecutiveUnedited >= THRESHOLD ? "eligible" : "counting";
  s.suspensionReason = "disabled by admin";
  return statusFor(category);
}

/** Quality complaint about an auto-sent reply -> immediate revocation. */
export function reportQualityIncident(category: EmailCategory): AutonomyStatus {
  const s = get(category);
  if (s.state === "auto_enabled") {
    s.state = "suspended";
    s.suspensionReason = "quality incident reported on auto-sent reply";
    s.enabledByAdmin = false;
  }
  return statusFor(category);
}

export function statusFor(category: EmailCategory): AutonomyStatus {
  const s = get(category);
  return {
    category,
    state: s.state,
    consecutiveUnedited: s.consecutiveUnedited,
    threshold: THRESHOLD,
    lastEditedAt: s.lastEditedAt,
    suspensionReason: s.suspensionReason,
    autoSentCount: s.autoSentCount,
    safetyBlocked: HIGH_RISK_CATEGORIES.includes(category),
  };
}

export function allStatuses(): AutonomyStatus[] {
  const categories: EmailCategory[] = [
    "howto",
    "troubleshooting",
    "project",
    "refund",
    "complaint",
    "quote",
    "followup",
  ];
  return categories.map(statusFor);
}

/** Should this draft go out without a human? Central decision point. */
export function shouldAutoSend(
  category: EmailCategory,
  risk: "low" | "moderate" | "high",
): boolean {
  const s = get(category);
  return (
    s.state === "auto_enabled" &&
    s.enabledByAdmin &&
    !HIGH_RISK_CATEGORIES.includes(category) &&
    risk === "low"
  );
}

/** Rebuild engine state from persisted reviews (restart-safe). */
export function rehydrate(reviews: ReviewRecord[]): void {
  states.clear();
  for (const r of [...reviews].sort((a, b) => a.reviewedAt.localeCompare(b.reviewedAt))) {
    recordReview(r);
  }
}
