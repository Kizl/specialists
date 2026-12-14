export type SaveResult = { ok: true } | { ok: false; reason: "conflict" | "unavailable" };

export interface InvoiceStore {
  /** Never throws. The caller must check `ok`. */
  save(invoice: Invoice): Promise<SaveResult>;
  find(id: string): Promise<Invoice | undefined>;
}

export interface Invoice { id: string; cents: number; status: "open" | "paid" }

export interface Rates { rate(currency: string): Promise<number> }
