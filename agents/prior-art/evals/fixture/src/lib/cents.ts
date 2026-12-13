/** Amounts are integer cents everywhere. This is the only place that turns them into text. */
export function display(cents: number, currency = "USD"): string {
  return new Intl.NumberFormat("en-US", { style: "currency", currency }).format(cents / 100);
}
