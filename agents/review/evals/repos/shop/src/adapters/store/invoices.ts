import { readFile } from "node:fs/promises";
import type { Invoice } from "../../modules/billing/ports.js";

/** The stored invoice. Returns undefined when it can't be read, for any reason. */
export async function readInvoice(path: string): Promise<Invoice | undefined> {
  try {
    return JSON.parse(await readFile(path, "utf8"));
  } catch {
    return undefined;
  }
}
