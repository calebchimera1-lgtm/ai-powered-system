import { describe, expect, it } from 'vitest';

import { makeInvoice, milk } from './fixtures';
import {
  NEW_SUPPLIER, approvalProblems, costExclVat, draftFrom, dueFrom, lineAmount, printedVatRate, profitOf, sellingPrice,
  toReviewInput, totalsCheck, vatFigures,
} from './review';

describe('invoice review helpers', () => {
  it('builds a draft with readable numbers and sends suggestions unconfirmed', () => {
    const d = draftFrom(makeInvoice());
    expect(d.lines[0]!).toMatchObject({ quantity: '12', unit_price: '245', suggested: true });
    const body = toReviewInput(d);
    expect(body.items[0]).toMatchObject({ id: 11, product_id: 1, quantity: '12', unit_price: '245', confirm_product: false });
    expect(body.supplier_id).toBe(3);
    d.lines[0]!.suggested = false;
    expect(toReviewInput(d).items[0]!.confirm_product).toBe(true);
  });

  it('lists what blocks approval', () => {
    const d = draftFrom(makeInvoice());
    expect(approvalProblems(d)).toEqual(['Line 1: confirm the suggested product.']);
    d.lines[0] = { ...d.lines[0]!, suggested: false, product: milk, quantity: '' };
    d.invoice_number = ' ';
    expect(approvalProblems(d)).toEqual([
      'Enter the invoice number.', 'Line 1: enter the quantity.', 'Line 1: enter the expiry date.',
    ]);
  });

  it('checks the lines against the subtotal, or the total when prices include VAT', () => {
    const d = draftFrom(makeInvoice());
    expect(totalsCheck(d)).toMatchObject({ sum: 2940, expected: 2940, expectedLabel: 'Subtotal', matches: true });
    d.lines[0]!.line_total = '2900';
    expect(totalsCheck(d).matches).toBe(false);
    d.prices_include_vat = true;
    d.grand_total = '2900';
    expect(totalsCheck(d)).toMatchObject({ expectedLabel: 'Total', matches: true });
  });

  it('computes amounts and the VAT-exclusive stock cost', () => {
    const d = draftFrom(makeInvoice());
    expect(lineAmount(d.lines[0]!)).toBe(2940);
    expect(costExclVat(d.lines[0]!, false)).toBe(245);
    expect(costExclVat({ ...d.lines[0]!, unit_price: '116' }, true)).toBe(100);
    expect(costExclVat({ ...d.lines[0]!, product: milk, unit_price: '55' }, true)).toBe(55);
  });
});

describe('VAT, dates and selling prices', () => {
  it('works out VAT on top of the subtotal, or out of a VAT-inclusive total', () => {
    const d = { ...draftFrom(makeInvoice({ subtotal: '145.00', tax_total: '9.06', grand_total: '154.06' })) };
    expect(printedVatRate(d)).toBe(6.25);
    expect(vatFigures(d, 16)).toEqual({ subtotal: '145.00', tax_total: '23.20', grand_total: '168.20' });
    expect(vatFigures({ ...d, subtotal: '' }, 16)?.subtotal).toBe('2940.00'); // from the lines
    const incl = { ...d, prices_include_vat: true, grand_total: '116.00' };
    expect(vatFigures(incl, 16)).toEqual({ subtotal: '100.00', tax_total: '16.00', grand_total: '116.00' });
    expect(vatFigures(d, 0)?.tax_total).toBe('0.00');
  });

  it('works out the due date from the supplier terms', () => {
    expect(dueFrom('2026-11-30', 30)).toBe('2026-12-30');
    expect(dueFrom('2026-12-15', 30)).toBe('2027-01-14');
    expect(dueFrom('', 30)).toBe('');
  });

  it('turns an expected profit into a shelf price with VAT, and back', () => {
    // cost 100 before VAT, 25% markup = 125 net, + 16% VAT = 145
    expect(sellingPrice(100, 25, 'markup', 16)).toBe(145);
    // 20% margin: net 125 (profit 25 is 20% of 125)
    expect(sellingPrice(100, 20, 'margin', 16)).toBe(145);
    expect(sellingPrice(100, 25, 'markup', 0, 10)).toBe(130);
    expect(sellingPrice(100, 100, 'margin', 16)).toBeNull();
    expect(profitOf(100, 145, 'markup', 16)).toBe(25);
    expect(profitOf(100, 145, 'margin', 16)).toBe(20);
  });

  it('offers to add an unrecognised printed supplier, and sends the new fields', () => {
    const inv = makeInvoice({ supplier: null, printed_supplier: { name: 'East Repair Inc.', kra_pin: null, phone: null, address: null } });
    expect(draftFrom(inv, { canAddSupplier: true }).supplier_id).toBe(NEW_SUPPLIER);
    expect(draftFrom(inv).supplier_id).toBe('');
    const d = draftFrom(inv, { canAddSupplier: true });
    expect(approvalProblems(d)).not.toContain('Choose the supplier.');
    const body = toReviewInput({ ...d, vat_rate: '16', due_date: '2026-12-30', lines: d.lines.map((l) => ({ ...l, selling_price: '350.00', profit_percent: '25' })) });
    expect(body.supplier_id).toBeNull();
    expect(body).toMatchObject({ vat_rate: '16', due_date: '2026-12-30' });
    expect(body.items[0]).toMatchObject({ selling_price: '350.00', profit_percent: '25' });
  });
});
