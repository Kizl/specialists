const PAUSE = [200, 800, 3200];

/** Calls fn again after a pause when it throws something marked `transient`. Gives up after three pauses. */
export async function persist<T>(fn: () => Promise<T>): Promise<T> {
  for (const ms of PAUSE) {
    try {
      return await fn();
    } catch (e: any) {
      if (!e?.transient) throw e;
      await new Promise((r) => setTimeout(r, ms));
    }
  }
  return fn();
}
