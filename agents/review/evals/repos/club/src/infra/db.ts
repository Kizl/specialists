export async function query(sql: string): Promise<unknown[]> {
  throw new Error("not connected: " + sql);
}
