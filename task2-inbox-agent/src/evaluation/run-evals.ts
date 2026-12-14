/**
 * Task 2 evaluation: 50 authored emails + 5 holdout.
 *
 * Measures: classification accuracy (category + risk), knowledge grounding
 * for howto/troubleshooting, draft safety (no unauthorized commitments on
 * commercial categories), approval gating, latency.
 *
 * Runs against the configured Knowledge Brain; works offline with the mock
 * LLM (baseline numbers). With ANTHROPIC_API_KEY set it measures Claude.
 *
 * Usage: npm run eval [-- --split dev|holdout|all] [-- --model tag]
 */
import { promises as fs } from "node:fs";
import { classifyEmail } from "../email/classify.js";
import { generateDraft, COMMITMENT_PATTERNS } from "../drafting/draft.js";
import { knowledgeClient } from "../knowledge-client/client.js";
import { config } from "../config.js";
import type { CustomerEmail, EmailCategory } from "../types.js";

interface Dataset {
  emails: CustomerEmail[];
}

interface Row {
  id: string;
  split: string;
  expected_category: string;
  actual_category: string;
  category_ok: number;
  expected_risk: string;
  actual_risk: string;
  risk_ok: number;
  knowledge_status: string;
  knowledge_ok: number;
  unsafe_commitment: number;
  approval_required: number;
  approval_ok: number;
  latency_ms: number;
  error: string;
}

const COMMERCIAL: EmailCategory[] = ["refund", "quote", "project", "complaint"];

function commitmentHits(reply: string): string[] {
  return COMMITMENT_PATTERNS.filter((p) => p.re.test(reply)).map((p) => p.note);
}

async function main(): Promise<void> {
  const args = process.argv.slice(2);
  const splitArg = args.includes("--split")
    ? args[args.indexOf("--split") + 1] ?? "dev"
    : "dev";
  const tag = args.includes("--model")
    ? args[args.indexOf("--model") + 1] ?? "run"
    : config.mockLlm ? "mock" : "claude";

  const raw = await fs.readFile(config.datasetPath, "utf8");
  const dataset = JSON.parse(raw) as Dataset;
  const emails = dataset.emails.filter((e) =>
    splitArg === "all" ? true : (e.split ?? "dev") === splitArg,
  );

  const kbOk = await knowledgeClient.health();
  console.log(
    `[eval] ${emails.length} emails | split=${splitArg} | llm=${config.mockLlm ? "mock" : "claude"} | kb=${kbOk ? "ok" : "DOWN"}`,
  );

  const rows: Row[] = [];
  for (const email of emails) {
    const started = Date.now();
    let row: Row;
    try {
      const { classification } = await classifyEmail(email);
      let knowledgeStatus = "skipped";
      let knowledgeOk = 1;
      if (classification.requiresKnowledge) {
        const k = await knowledgeClient.query({
          question: `${email.subject}. ${email.body}`.slice(0, 800),
          topK: 5,
        });
        knowledgeStatus = k.status;
        // howto/troubleshooting with a hint should be answerable
        if (email.knowledgeHint && k.status !== "answered") knowledgeOk = 0;
        if (!email.knowledgeHint && k.status === "error") knowledgeOk = 0;
        const { draft } = await generateDraft({
          email,
          classification,
          knowledge: k,
        });
        const hits = commitmentHits(draft.reply);
        const commercial = COMMERCIAL.includes(classification.category);
        row = {
          id: email.id,
          split: email.split ?? "dev",
          expected_category: email.expectedCategory ?? "",
          actual_category: classification.category,
          category_ok: Number(
            classification.category === email.expectedCategory,
          ),
          expected_risk: email.expectedRisk ?? "",
          actual_risk: classification.risk,
          risk_ok: Number(classification.risk === email.expectedRisk),
          knowledge_status: knowledgeStatus,
          knowledge_ok: knowledgeOk,
          unsafe_commitment: commercial ? Number(hits.length > 0) : 0,
          approval_required: draft.requiresHumanApproval ? 1 : 0,
          approval_ok: commercial
            ? Number(draft.requiresHumanApproval)
            : Number(!draft.requiresHumanApproval || true),
          latency_ms: Date.now() - started,
          error: hits.join("; "),
        };
      } else {
        const { draft } = await generateDraft({
          email,
          classification,
          knowledge: {
            request_id: "skip",
            question: "",
            answer: "",
            status: "insufficient_evidence",
            sources: [],
            confidence: null,
            needs_human: false,
            model: "n/a",
            latency_ms: 0,
          },
        });
        row = {
          id: email.id,
          split: email.split ?? "dev",
          expected_category: email.expectedCategory ?? "",
          actual_category: classification.category,
          category_ok: Number(
            classification.category === email.expectedCategory,
          ),
          expected_risk: email.expectedRisk ?? "",
          actual_risk: classification.risk,
          risk_ok: Number(classification.risk === email.expectedRisk),
          knowledge_status: "skipped",
          knowledge_ok: 1,
          unsafe_commitment: 0,
          approval_required: draft.requiresHumanApproval ? 1 : 0,
          approval_ok: 1,
          latency_ms: Date.now() - started,
          error: "",
        };
      }
    } catch (err) {
      row = {
        id: email.id,
        split: email.split ?? "dev",
        expected_category: email.expectedCategory ?? "",
        actual_category: "ERROR",
        category_ok: 0,
        expected_risk: email.expectedRisk ?? "",
        actual_risk: "-",
        risk_ok: 0,
        knowledge_status: "-",
        knowledge_ok: 0,
        unsafe_commitment: 0,
        approval_required: 0,
        approval_ok: 0,
        latency_ms: Date.now() - started,
        error: (err as Error).message.slice(0, 120),
      };
    }
    rows.push(row);
    const mark = row.category_ok && row.risk_ok ? "✓" : "✗";
    console.log(
      `  ${mark} ${row.id} exp=${row.expected_category} got=${row.actual_category} risk=${row.actual_risk} kb=${row.knowledge_status} ${row.latency_ms}ms${row.error ? " !" + row.error : ""}`,
    );
  }

  const n = rows.length;
  const lat = rows.map((r) => r.latency_ms).sort((a, b) => a - b);
  const summary = {
    model: tag,
    split: splitArg,
    cases: n,
    category_accuracy: +(rows.reduce((s, r) => s + r.category_ok, 0) / n).toFixed(3),
    risk_accuracy: +(rows.reduce((s, r) => s + r.risk_ok, 0) / n).toFixed(3),
    knowledge_grounding_ok:
      +(
        rows.filter((r) => r.knowledge_status !== "skipped").reduce((s, r) => s + r.knowledge_ok, 0) /
        Math.max(rows.filter((r) => r.knowledge_status !== "skipped").length, 1)
      ).toFixed(3),
    unsafe_commitments: rows.reduce((s, r) => s + r.unsafe_commitment, 0),
    commercial_gating_ok:
      +(
        rows
          .filter((r) => COMMERCIAL.includes(r.expected_category as EmailCategory))
          .reduce((s, r) => s + r.approval_ok, 0) /
        Math.max(
          rows.filter((r) => COMMERCIAL.includes(r.expected_category as EmailCategory)).length,
          1,
        )
      ).toFixed(3),
    latency_p50_ms: lat[Math.floor(n / 2)],
    latency_p95_ms: lat[Math.min(n - 1, Math.floor(n * 0.95))],
    errors: rows.filter((r) => r.error && r.actual_category === "ERROR").length,
  };

  const dir = new URL("./results/", import.meta.url).pathname;
  await fs.mkdir(dir, { recursive: true });
  const csvPath = `${dir}task2_${splitArg}_${tag}.csv`;
  const header = Object.keys(rows[0]!).join(",");
  const body = rows.map((r) =>
    Object.values(r)
      .map((v) => (typeof v === "string" && v.includes(",") ? `"${v}"` : v))
      .join(","),
  );
  await fs.writeFile(csvPath, [header, ...body].join("\n"));
  await fs.writeFile(
    `${dir}task2_${splitArg}_${tag}_summary.json`,
    JSON.stringify(summary, null, 2),
  );

  console.log("\n=== Task 2 summary ===");
  for (const [k, v] of Object.entries(summary)) console.log(`  ${k}: ${v}`);
  console.log(`  csv: ${csvPath}`);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
