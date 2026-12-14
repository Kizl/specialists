export interface Account { id: string; email: string; country: string }

export function displayName(a: Account): string {
  return a.email.split("@")[0];
}
