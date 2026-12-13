import { createHmac, timingSafeEqual } from "node:crypto";

/** True when `given` is the hex HMAC-SHA256 of the raw body. Compares in constant time. */
export function sealed(body: string, given: string, secret: string): boolean {
  const want = Buffer.from(createHmac("sha256", secret).update(body).digest("hex"));
  const got = Buffer.from(given);
  return want.length === got.length && timingSafeEqual(want, got);
}
