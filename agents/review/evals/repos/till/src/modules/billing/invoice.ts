import { displayName, type Account } from "../accounts/index.js";

export interface Invoice { id: string; cents: number; due: number; paid: boolean }

export function isOverdue(invoice: Invoice): boolean {
  if (invoice.paid) return false;
  const now = Date.now();
  return invoice.due < now;
}

export function reminder(account: Account, invoice: Invoice): string {
  const who = displayName(account);
  const amount = (invoice.cents / 100).toFixed(2);
  return `Dear ${who}, please pay ${amount} for invoice ${invoice.id}.`;
}

export function total(invoices: Invoice[]): number {
  const open = invoices.filter((i) => !i.paid);
  return open.reduce((sum, i) => sum + i.cents, 0);
}
