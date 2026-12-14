import { type OrderRecord } from "./types";
import { formatPrice } from "./types";
export function renderOrder(order: OrderRecord): string { return formatPrice(order); }
