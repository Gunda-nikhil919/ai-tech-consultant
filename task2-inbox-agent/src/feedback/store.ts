/**
 * Persistent store: processed emails + review history (JSON file with
 * atomic writes — fine at inbox scale; swap for SQLite behind this class).
 */
import { promises as fs } from "node:fs";
import path from "node:path";
import { config } from "../config.js";
import type {
  CustomerEmail,
  ProcessedEmail,
  ReviewAction,
  ReviewRecord,
} from "../types.js";

interface PersistedShape {
  emails: ProcessedEmail[];
  reviews: ReviewRecord[];
}

export class Store {
  private emails = new Map<string, ProcessedEmail>();
  private reviews: ReviewRecord[] = [];
  private loaded = false;

  constructor(private readonly filePath: string = config.storePath) {}

  async load(): Promise<void> {
    if (this.loaded) return;
    try {
      const raw = await fs.readFile(this.filePath, "utf8");
      const data = JSON.parse(raw) as PersistedShape;
      this.emails = new Map(data.emails.map((e) => [e.email.id, e]));
      this.reviews = data.reviews ?? [];
    } catch {
      this.emails = new Map();
      this.reviews = [];
    }
    this.loaded = true;
  }

  private async persist(): Promise<void> {
    const data: PersistedShape = {
      emails: [...this.emails.values()],
      reviews: this.reviews,
    };
    await fs.mkdir(path.dirname(this.filePath), { recursive: true });
    // Unique tmp name avoids collisions between concurrent writers.
    const tmp = `${this.filePath}.${process.pid}.${Date.now()}.tmp`;
    await fs.writeFile(tmp, JSON.stringify(data, null, 2), "utf8");
    await fs.rename(tmp, this.filePath); // atomic replace
  }

  async upsertEmail(record: ProcessedEmail): Promise<void> {
    await this.load();
    this.emails.set(record.email.id, record);
    await this.persist();
  }

  async getEmail(id: string): Promise<ProcessedEmail | undefined> {
    await this.load();
    return this.emails.get(id);
  }

  async listEmails(): Promise<ProcessedEmail[]> {
    await this.load();
    return [...this.emails.values()].sort((a, b) =>
      b.email.receivedAt.localeCompare(a.email.receivedAt),
    );
  }

  async addReview(review: ReviewRecord): Promise<void> {
    await this.load();
    this.reviews.push(review);
    await this.persist();
  }

  async listReviews(): Promise<ReviewRecord[]> {
    await this.load();
    return [...this.reviews];
  }

  /** Reviews for one category, oldest first (autonomy counting order). */
  async reviewsFor(category: string): Promise<ReviewRecord[]> {
    await this.load();
    return this.reviews
      .filter((r) => r.category === category)
      .sort((a, b) => a.reviewedAt.localeCompare(b.reviewedAt));
  }

  /** Load dataset emails that are not yet in the store. */
  async importDataset(dataset: CustomerEmail[]): Promise<number> {
    await this.load();
    let added = 0;
    for (const email of dataset) {
      if (!this.emails.has(email.id)) {
        this.emails.set(email.id, {
          email,
          classification: null,
          knowledge: null,
          draft: null,
          status: "received",
          review: null,
          error: null,
          processedAt: null,
        });
        added++;
      }
    }
    if (added) await this.persist();
    return added;
  }
}

export const store = new Store();

/** Documented "unchanged" rule: NFC + trim + collapse whitespace. */
export function normalizeForCompare(text: string): string {
  return text.normalize("NFC").replace(/\s+/g, " ").trim();
}

export function isUnedited(draftText: string, finalText: string): boolean {
  return normalizeForCompare(draftText) === normalizeForCompare(finalText);
}
