import pg from "pg";

const pool = new pg.Pool();

export function rows<T>(sql: string, params: unknown[] = []): Promise<T[]> {
  return pool.query(sql, params).then((r) => r.rows as T[]);
}

/** Runs fn inside BEGIN/COMMIT and rolls back if it throws. */
export async function atomically<T>(fn: (c: pg.PoolClient) => Promise<T>): Promise<T> {
  const c = await pool.connect();
  try {
    await c.query("BEGIN");
    const out = await fn(c);
    await c.query("COMMIT");
    return out;
  } catch (e) {
    await c.query("ROLLBACK");
    throw e;
  } finally {
    c.release();
  }
}
