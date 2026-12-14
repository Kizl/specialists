export interface Member { id: string; joined: string }

export const isNew = (m: Member, today: string) => m.joined === today;
