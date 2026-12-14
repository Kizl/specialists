export class Declined extends Error {
  constructor(readonly reason: string) { super(reason); }
}

export const gateway = {
  /** Throws Declined when the bank says no, and anything else when the call itself fails. */
  async charge(card: string, cents: number): Promise<{ id: string }> {
    const res = await fetch("https://pay.example.com/charge", { method: "POST", body: JSON.stringify({ card, cents }) });
    if (res.status === 402) throw new Declined(await res.text());
    if (!res.ok) throw new Error(`gateway: ${res.status}`);
    return (await res.json()) as { id: string };
  },
};
