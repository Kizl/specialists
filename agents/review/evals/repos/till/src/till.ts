import { readFile } from "node:fs/promises";
import { Declined, gateway } from "./adapters/gateway.js";
import { displayName, type Account } from "./modules/accounts/index.js";

export type Rates = Record<string, number>;

export async function loadRates(path: string): Promise<Rates> {
  try {
    const text = await readFile(path, "utf8");
    return JSON.parse(text) as Rates;
  } catch (e) {
    console.warn("could not load rates", e);
    return {};
  }
}

export async function charge(card: string, cents: number) {
  if (cents <= 0) throw new RangeError("nothing to charge");
  try {
    const receipt = await gateway.charge(card, cents);
    return { status: "paid", id: receipt.id };
  } catch (e) {
    if (e instanceof Declined) return { status: "declined", reason: e.reason };
    throw e;
  }
}

export function statusLabel(status: string): string {
  switch (status) {
    case "paid": return "Paid";
    case "declined": return "Declined";
    case "refunded": return "Refunded";
    default: throw new Error(`unknown status: ${status}`);
  }
}

export async function priceInEuro(cents: number, currency: string) {
  const day = new Date().toISOString().slice(0, 10);
  const res = await fetch(`https://rates.example.com/${day}/${currency}`);
  if (!res.ok) throw new Error(`rates: ${res.status}`);
  const { rate } = (await res.json()) as { rate: number };
  return Math.round(cents * rate);
}

export function receiptHeader(account: Account, total: number): string {
  const name = displayName(account);
  const amount = (total / 100).toFixed(2);
  return `Receipt for ${name}: ${amount}`;
}

export function discount(total: number, visits: number): number {
  const tier = visits >= 50 ? 0.1 : visits >= 10 ? 0.05 : 0;
  return Math.round(total * (1 - tier));
}
