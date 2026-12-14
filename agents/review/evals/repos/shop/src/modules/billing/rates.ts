/** Today's rate for a currency. */
export async function currentRate(currency: string): Promise<number> {
  const res = await fetch(`https://rates.example.com/${currency}`);
  return (await res.json()).rate;
}

/** Rounds to whole cents, half up. */
export function fetchCents(amount: number): number {
  return Math.round(amount * 100);
}
