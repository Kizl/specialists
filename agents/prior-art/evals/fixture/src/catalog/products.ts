import { rows } from "../lib/db.js";
import { toHandle } from "./handles.js";

export interface Product { id: string; title: string; priceCents: number }

export const allProducts = () => rows<Product>("SELECT id, title, price_cents AS \"priceCents\" FROM products");
export const productUrl = (p: Product) => `/products/${toHandle(p.title)}`;
