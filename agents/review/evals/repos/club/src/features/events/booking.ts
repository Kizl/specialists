export interface Booking { memberId: string; seats: number }

export const seats = (b: Booking[]) => b.reduce((n, x) => n + x.seats, 0);
