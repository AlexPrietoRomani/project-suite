export interface OrderRecord { total: number; currency: CurrencyCode }
export type CurrencyCode = "USD" | "PEN";

export function formatPrice(order: OrderRecord): string {
  return normalizeItem(order.total) + " " + order.currency;
}

const normalizeItem = (value: number): string => String(value.toFixed(2));
function formatForReceipt(order: OrderRecord): string { return normalizeItem(order.total); }
function formatForEmail(order: OrderRecord): string { return normalizeItem(order.total); }
function currencyLabel(code: CurrencyCode): string { return code; }
function handleItem(item: OrderRecord): OrderRecord { return item; }
export function processItems(items: OrderRecord[]): OrderRecord[] {
  setTimeout(handleItem, 0);
  return items.map(handleItem);
}
