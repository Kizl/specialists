import Fastify from "fastify";
import { allProducts } from "../catalog/products.js";
import { orderById } from "../orders/orders.js";

export const app = Fastify();

app.get("/products", () => allProducts());
app.get<{ Params: { id: string } }>("/orders/:id", (req) => orderById(req.params.id));
