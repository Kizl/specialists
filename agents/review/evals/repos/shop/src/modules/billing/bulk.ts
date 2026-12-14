import { currentRate } from "./rates.js";

export async function convertAll(cents: number[], currency: string): Promise<number[]> {
  return convertWith(cents, currentRate, currency);
}

export async function convertWith(cents: number[], rate: (currency: string) => Promise<number>, currency: string): Promise<number[]> {
  const r = await rate(currency);
  return cents.map((c) => Math.round(c * r));
}
