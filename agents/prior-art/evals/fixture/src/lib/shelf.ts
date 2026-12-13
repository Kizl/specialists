/** Remembers values for a while, in this process only. */
export class Shelf<V> {
  private items = new Map<string, { value: V; until: number }>();
  constructor(private ttlMs: number, private now: () => number = Date.now) {}
  put(key: string, value: V) {
    this.items.set(key, { value, until: this.now() + this.ttlMs });
  }
  get(key: string): V | undefined {
    const hit = this.items.get(key);
    if (!hit || hit.until < this.now()) return undefined;
    return hit.value;
  }
}
