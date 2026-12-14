import { describe, expect, it, beforeEach } from "vitest";
import {
  enableAutonomy,
  rehydrate,
  recordReview,
  shouldAutoSend,
  statusFor,
  reportQualityIncident,
  THRESHOLD,
} from "../src/feedback/autonomy.js";
import type { ReviewRecord } from "../src/types.js";

function review(
  category: ReviewRecord["category"],
  action: ReviewRecord["action"],
  unedited: boolean,
  at: string,
): ReviewRecord {
  return {
    emailId: `x-${at}`,
    action,
    draftText: "draft",
    finalText: unedited ? "draft" : "changed by human",
    reason: "",
    reviewedBy: "t",
    reviewedAt: at,
    wasUnedited: unedited,
    promptVersion: "v1.2.0",
    model: "mock",
    category,
  };
}

beforeEach(() => rehydrate([]));

describe("20-consecutive autonomy rule", () => {
  it("counts consecutive unedited approvals per category", () => {
    for (let i = 0; i < 19; i++) {
      recordReview(review("howto", "approve", true, `2026-12-01T00:${String(i).padStart(2, "0")}:00Z`));
    }
    expect(statusFor("howto").state).toBe("counting");
    expect(statusFor("howto").consecutiveUnedited).toBe(19);
    recordReview(review("howto", "approve", true, "2026-12-01T01:00:00Z"));
    expect(statusFor("howto").state).toBe("eligible");
    expect(statusFor("howto").consecutiveUnedited).toBe(THRESHOLD);
  });

  it("an edit resets the streak", () => {
    for (let i = 0; i < 10; i++) recordReview(review("howto", "approve", true, `t${i}`));
    recordReview(review("howto", "edit", false, "t-edit"));
    expect(statusFor("howto").consecutiveUnedited).toBe(0);
    expect(statusFor("howto").state).toBe("counting");
    expect(statusFor("howto").lastEditedAt).toBe("t-edit");
  });

  it("does not count an approve where the human actually changed text", () => {
    // action=approve but wasUnedited=false must NOT count
    for (let i = 0; i < 25; i++) {
      recordReview(review("howto", "approve", i !== 5, `t${i}`));
    }
    // the one unedited at i=5 then everything else unedited -> streak from 5
    expect(statusFor("howto").consecutiveUnedited).toBe(19);
    expect(statusFor("howto").state).toBe("counting");
  });

  it("safety-blocked categories never leave counting even at threshold", () => {
    for (let i = 0; i < 25; i++) recordReview(review("refund", "approve", true, `t${i}`));
    const s = statusFor("refund");
    expect(s.safetyBlocked).toBe(true);
    expect(s.state).toBe("counting");
    expect(() => enableAutonomy("refund")).toThrow(/safety-blocked/);
    expect(shouldAutoSend("refund", "low")).toBe(false);
  });

  it("requires threshold before enable", () => {
    recordReview(review("followup", "approve", true, "t0"));
    expect(() => enableAutonomy("followup")).toThrow(/1\/20/);
  });

  it("auto-send works only when enabled, and only low risk", () => {
    for (let i = 0; i < THRESHOLD; i++) recordReview(review("howto", "approve", true, `t${i}`));
    expect(shouldAutoSend("howto", "low")).toBe(false); // eligible, not enabled
    enableAutonomy("howto");
    expect(shouldAutoSend("howto", "low")).toBe(true);
    expect(shouldAutoSend("howto", "high")).toBe(false);
    expect(shouldAutoSend("complaint", "low")).toBe(false); // other categories untouched
  });

  it("three post-enable edits suspend autonomy", () => {
    for (let i = 0; i < THRESHOLD; i++) recordReview(review("troubleshooting", "approve", true, `t${i}`));
    enableAutonomy("troubleshooting");
    recordReview(review("troubleshooting", "edit", false, "e1"));
    recordReview(review("troubleshooting", "edit", false, "e2"));
    expect(statusFor("troubleshooting").state).toBe("counting");
    recordReview(review("troubleshooting", "edit", false, "e3"));
    expect(statusFor("troubleshooting").state).toBe("suspended");
    expect(shouldAutoSend("troubleshooting", "low")).toBe(false);
  });

  it("quality incident immediately revokes auto-send", () => {
    for (let i = 0; i < THRESHOLD; i++) recordReview(review("followup", "approve", true, `t${i}`));
    enableAutonomy("followup");
    expect(shouldAutoSend("followup", "low")).toBe(true);
    reportQualityIncident("followup");
    expect(statusFor("followup").state).toBe("suspended");
    expect(shouldAutoSend("followup", "low")).toBe(false);
  });

  it("rehydrate rebuilds counters from history (restart-safe)", () => {
    const reviews: ReviewRecord[] = [];
    for (let i = 0; i < THRESHOLD; i++) reviews.push(review("howto", "approve", true, `t${i}`));
    rehydrate(reviews);
    expect(statusFor("howto").consecutiveUnedited).toBe(THRESHOLD);
    expect(statusFor("howto").state).toBe("eligible");
  });
});
