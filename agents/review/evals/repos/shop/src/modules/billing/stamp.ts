/** A reference such as 2026-000123. */
export function nextReference(count: number): string {
  return `${new Date().getFullYear()}-${String(count).padStart(6, "0")}`;
}

export function formatReference(year: number, count: number): string {
  return `${year}-${String(count).padStart(6, "0")}`;
}
