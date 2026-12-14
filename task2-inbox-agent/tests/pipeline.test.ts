import { describe, expect, it } from "vitest";
import { heuristicClassify } from "../src/email/classify.js";
import { applyGuardrails, mockDraft } from "../src/drafting/draft.js";
import { isUnedited, normalizeForCompare } from "../src/feedback/store.js";
import type {
  Classification,
  CustomerEmail,
  KnowledgeQueryResult,
} from "../src/types.js";

function email(subject: string, body: string): CustomerEmail {
  return {
    id: "T-1",
    from: "c@example.com",
    customerName: "Test Customer",
    subject,
    body,
    receivedAt: "2026-12-01T00:00:00Z",
  };
}

const answered: KnowledgeQueryResult = {
  request_id: "r1",
  question: "q",
  answer: "Open Settings > Payments to change the price.",
  status: "answered",
  sources: [{ title: "Payments", url: "http://kb/payments", relevance: 0.1 }],
  confidence: 0.8,
  needs_human: false,
  model: "mock",
  latency_ms: 5,
};

const failed: KnowledgeQueryResult = {
  request_id: "r2",
  question: "q",
  answer: "",
  status: "error",
  sources: [],
  confidence: null,
  needs_human: true,
  model: "n/a",
  latency_ms: 0,
  error: "timeout",
};

describe("classification heuristics", () => {
  it("detects refund intent", () => {
    const c = heuristicClassify(email("Money back", "I want a refund, cancel my plan now"));
    expect(c.category).toBe("refund");
    expect(c.risk).toBe("high");
  });
  it("detects troubleshooting", () => {
    const c = heuristicClassify(email("Broken", "Checkout is not working, payment error"));
    expect(c.category).toBe("troubleshooting");
  });
  it("detects followup", () => {
    const c = heuristicClassify(email("Any update?", "Following up on ticket 4471, did you receive it?"));
    expect(c.category).toBe("followup");
  });
  it("defaults howto for product questions", () => {
    const c = heuristicClassify(email("Logo", "How do I change my site logo?"));
    expect(c.category).toBe("howto");
    expect(c.requiresKnowledge).toBe(true);
  });
});

describe("guardrails", () => {
  const cls: Classification = {
    category: "refund",
    risk: "high",
    urgency: "normal",
    summary: "s",
    requiresKnowledge: true,
  };

  it("holds the reply when knowledge is unavailable", () => {
    const out = applyGuardrails(
      "You are definitely right, we will refund you today.",
      cls,
      failed,
      [],
    );
    expect(out).toMatch(/follow up|specialist|checking/i);
    expect(out).not.toMatch(/refund you today/i);
    expect(cls.requiresKnowledge).toBe(true);
  });

  it("flags commercial replies that lack review-routing language", () => {
    const notes: string[] = [];
    // No "review/follow up/get back" phrasing -> must be flagged.
    applyGuardrails("Your refund is being processed right now.", cls, answered, notes);
    expect(notes.some((n) => /human review/.test(n))).toBe(true);
    // Reply that already routes to review stays untouched.
    const safe: string[] = [];
    applyGuardrails("We will review this and get back to you.", cls, answered, safe);
    expect(safe.some((n) => /human review/.test(n))).toBe(false);
  });
});

describe("mock drafter", () => {
  it("uses knowledge answer when available", () => {
    const cls: Classification = {
      category: "howto", risk: "low", urgency: "normal",
      summary: "s", requiresKnowledge: true,
    };
    const d = mockDraft(email("Price", "how to change price"), cls, answered);
    expect(d.reply).toContain("Settings > Payments");
    expect(d.nextAction).toBe("send");
  });
  it("escalates when knowledge failed", () => {
    const cls: Classification = {
      category: "howto", risk: "low", urgency: "normal",
      summary: "s", requiresKnowledge: true,
    };
    const d = mockDraft(email("Price", "how to change price"), cls, failed);
    expect(d.nextAction).toBe("escalate_to_expert");
  });
});

describe("unedited comparison rule", () => {
  it("normalizes whitespace and NFC", () => {
    expect(normalizeForCompare("  Hi   there \n")).toBe("Hi there");
    expect(isUnedited("Hello  world", "Hello world")).toBe(true);
    expect(isUnedited("Hello world", "Hello world!")).toBe(false);
    // NFC vs NFD accent forms compare equal
    expect(isUneditedSafe()).toBe(true);
  });
});

function isUneditedSafe(): boolean {
  const nfc = "Café".normalize("NFC");
  const nfd = "Café".normalize("NFD");
  return isUnedited(nfc, nfd);
}
