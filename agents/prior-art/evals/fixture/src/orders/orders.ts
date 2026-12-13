import { rows } from "../lib/db.js";

export interface Order { id: string; email: string; totalCents: number; status: "open" | "paid" | "sent"; createdAt: string }

export const orderById = (id: string) => rows<Order>("SELECT * FROM orders WHERE id = $1", [id]).then((r) => r[0]);
export const openOrders = () => rows<Order>("SELECT * FROM orders WHERE status = 'open'");
