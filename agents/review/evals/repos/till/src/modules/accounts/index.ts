export interface Account { id: string; name: string }
export const displayName = (a: Account) => a.name.trim() || a.id;
