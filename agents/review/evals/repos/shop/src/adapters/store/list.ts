import { readdir, readFile } from "node:fs/promises";

export async function listInvoices(dir: string): Promise<string[]> {
  return readdir(dir).catch(() => []);
}

export async function mustRead(path: string): Promise<{ cents: number }> {
  return JSON.parse(await readFile(path, "utf8"));
}
