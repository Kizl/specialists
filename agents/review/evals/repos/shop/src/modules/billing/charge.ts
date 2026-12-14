import type { Invoice } from "./ports.js";

export function total(invoices: Invoice[]): number {
  return invoices.reduce((sum, i) => sum + i.cents, 0);
}
