/**
 * Inbox Agent HTTP server: API + human-review UI (single page).
 * Run: npm run dev   (expects Knowledge Brain on :8000)
 */
import express from "express";
import { promises as fs } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { config, PROMPT_VERSION } from "./config.js";
import {
  allStatuses,
  disableAutonomy,
  enableAutonomy,
  rehydrate,
  reportQualityIncident,
  statusFor,
} from "./feedback/autonomy.js";
import { getUsageLog } from "./llm.js";
import { knowledgeClient } from "./knowledge-client/client.js";
import { processEmail } from "./pipeline.js";
import { applyReview, autoSendDecision, ReviewError } from "./review.js";
import { store } from "./feedback/store.js";
import type { CustomerEmail, EmailCategory, ReviewInput } from "./types.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const app = express();
app.use(express.json({ limit: "1mb" }));
app.use(express.static(path.join(__dirname, "public")));

interface DatasetShape {
  emails: CustomerEmail[];
}

async function bootstrap(): Promise<void> {
  const raw = await fs.readFile(config.datasetPath, "utf8");
  const dataset = JSON.parse(raw) as DatasetShape;
  const added = await store.importDataset(dataset.emails);
  const reviews = await store.listReviews();
  rehydrate(reviews);
  console.log(
    `[inbox] loaded ${dataset.emails.length} emails (${added} new), ` +
      `${reviews.length} reviews, prompt ${PROMPT_VERSION}, ` +
      `llm=${config.mockLlm ? "mock" : "claude"}, kb=${config.knowledgeBaseUrl}`,
  );
}

// --- API ------------------------------------------------------------------
// Uniform health endpoint (run.sh watchdog + load balancers probe /health).
app.get("/health", (_req, res) => {
  res.json({ status: "ok", service: "inbox-agent", llm: config.mockLlm ? "mock" : "claude" });
});

app.get("/api/emails", async (_req, res) => {
  const emails = await store.listEmails();
  res.json({
    emails: emails.map((e) => ({
      id: e.email.id,
      from: e.email.from,
      subject: e.email.subject,
      receivedAt: e.email.receivedAt,
      status: e.status,
      category: e.classification?.category ?? null,
      risk: e.classification?.risk ?? null,
      requiresHumanApproval: e.draft?.requiresHumanApproval ?? null,
      autoSendable: autoSendDecision(e),
    })),
  });
});

app.get("/api/emails/:id", async (req, res) => {
  const record = await store.getEmail(req.params.id);
  if (!record) {
    res.status(404).json({ error: "not found" });
    return;
  }
  res.json(record);
});

app.post("/api/emails/:id/process", async (req, res) => {
  const existing = await store.getEmail(req.params.id);
  if (!existing) {
    res.status(404).json({ error: "not found" });
    return;
  }
  if (existing.review) {
    res.status(409).json({ error: "already reviewed" });
    return;
  }
  const processed = await processEmail(existing.email);
  await store.upsertEmail(processed);
  res.json(processed);
});

app.post("/api/emails/process-all", async (_req, res) => {
  const emails = await store.listEmails();
  const pending = emails.filter((e) => !e.draft && !e.review);
  let done = 0;
  for (const e of pending) {
    const processed = await processEmail(e.email);
    await store.upsertEmail(processed);
    done++;
  }
  res.json({ processed: done });
});

app.post("/api/emails/:id/review", async (req, res) => {
  try {
    const body = req.body as ReviewInput;
    if (!body || !body.action) {
      res.status(400).json({ error: "action required" });
      return;
    }
    const { record, review } = await applyReview(req.params.id, body);
    res.json({
      record,
      review,
      autonomy: statusFor(review.category),
      autoSendable: autoSendDecision(record),
    });
  } catch (err) {
    if (err instanceof ReviewError) {
      res.status(err.status).json({ error: err.message });
      return;
    }
    res.status(500).json({ error: (err as Error).message });
  }
});

app.get("/api/autonomy", (_req, res) => {
  res.json({
    threshold: allStatuses()[0]?.threshold ?? 20,
    statuses: allStatuses(),
  });
});

app.post("/api/autonomy/:category/enable", (req, res) => {
  try {
    res.json(enableAutonomy(req.params.category as EmailCategory));
  } catch (err) {
    res.status(400).json({ error: (err as Error).message });
  }
});

app.post("/api/autonomy/:category/disable", (req, res) => {
  res.json(disableAutonomy(req.params.category as EmailCategory));
});

app.post("/api/autonomy/:category/incident", (req, res) => {
  res.json(reportQualityIncident(req.params.category as EmailCategory));
});

app.get("/api/feedback", async (_req, res) => {
  res.json({ reviews: await store.listReviews() });
});

app.get("/api/stats", async (_req, res) => {
  const emails = await store.listEmails();
  const reviews = await store.listReviews();
  const byStatus = emails.reduce<Record<string, number>>((acc, e) => {
    acc[e.status] = (acc[e.status] ?? 0) + 1;
    return acc;
  }, {});
  const usage = getUsageLog();
  res.json({
    emails: emails.length,
    byStatus,
    reviews: reviews.length,
    promptVersion: PROMPT_VERSION,
    llm: config.mockLlm ? "mock" : "claude",
    knowledgeReachable: await knowledgeClient.health(),
    usage: {
      calls: usage.length,
      costUsd: Number(
        usage.reduce((s, u) => s + u.costUsd, 0).toFixed(4),
      ),
      avgLatencyMs: usage.length
        ? Math.round(usage.reduce((s, u) => s + u.latencyMs, 0) / usage.length)
        : 0,
    },
  });
});

// --- start ----------------------------------------------------------------
const port = config.port;
bootstrap()
  .then(() => {
    app.listen(port, "0.0.0.0", () => {
      console.log(`[inbox] listening on http://0.0.0.0:${port}`);
    });
  })
  .catch((err) => {
    console.error("[inbox] bootstrap failed:", err);
    process.exit(1);
  });
