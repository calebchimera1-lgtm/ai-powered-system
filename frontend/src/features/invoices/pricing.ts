/**
 * Selling-price and VAT arithmetic for the invoice review screen.
 *
 * Profit is a percentage of the selling price before VAT (the profit margin), as in the
 * project documentation: price before VAT = cost / (1 − margin). Shelf prices include VAT.
 */

const round2 = (n: number) => Math.round(n * 100) / 100;

/** Shelf price (VAT included) that earns `marginPercent` on `costExclVat`. */
export function suggestedPrice(costExclVat: number | null, marginPercent: number, vatRate: number, roundUpToShilling = true): number | null {
  if (costExclVat === null || !Number.isFinite(costExclVat) || costExclVat <= 0) return null;
  if (!Number.isFinite(marginPercent) || marginPercent < 0 || marginPercent >= 100) return null;
  const beforeVat = costExclVat / (1 - marginPercent / 100);
  const gross = beforeVat * (1 + (Number.isFinite(vatRate) ? vatRate : 0) / 100);
  // Tiny tolerance so a price that is already whole is not pushed up by float error.
  return roundUpToShilling ? Math.ceil(gross - 1e-9) : round2(gross);
}

/** Profit margin (% of the price before VAT) that a shelf price gives on a cost. */
export function marginOf(shelfPrice: number | null, costExclVat: number | null, vatRate: number): number | null {
  if (shelfPrice === null || costExclVat === null || !(shelfPrice > 0)) return null;
  const beforeVat = shelfPrice / (1 + vatRate / 100);
  return Math.round(((beforeVat - costExclVat) / beforeVat) * 1000) / 10;
}

/** VAT on a subtotal (VAT excluded) and the resulting total. */
export function vatAndTotal(subtotal: number, ratePercent: number): { vat: number; total: number } {
  const vat = round2((subtotal * ratePercent) / 100);
  return { vat, total: round2(subtotal + vat) };
}

/** The VAT rate a subtotal and VAT amount imply, rounded to one decimal. */
export function impliedRate(subtotal: number | null, vat: number | null): number | null {
  if (subtotal === null || vat === null || !(subtotal > 0)) return null;
  return Math.round((vat / subtotal) * 1000) / 10;
}
