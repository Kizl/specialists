export class CardDeclined extends Error {}

/** Handles the failures we know. Everything else is thrown again. */
export function declinedOrThrow(e: unknown): "declined" {
  if (e instanceof CardDeclined) return "declined";
  throw e;
}

export function toDeclined(_e: unknown): "declined" {
  return "declined";
}
