/** Import the email dataset into the store: npm run seed */
import { promises as fs } from "node:fs";
import { config } from "../config.js";
import { store } from "../feedback/store.js";
import type { CustomerEmail } from "../types.js";

async function main(): Promise<void> {
  const raw = await fs.readFile(config.datasetPath, "utf8");
  const dataset = JSON.parse(raw) as { emails: CustomerEmail[] };
  const added = await store.importDataset(dataset.emails);
  const dev = dataset.emails.filter((e) => e.split !== "holdout").length;
  const holdout = dataset.emails.length - dev;
  console.log(
    `seeded: ${added} new (${dataset.emails.length} total = ${dev} dev + ${holdout} holdout) -> ${config.storePath}`,
  );
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
