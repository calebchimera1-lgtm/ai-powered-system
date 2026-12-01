import { describe, expect, it } from 'vitest';

import { impliedRate, marginOf, suggestedPrice, vatAndTotal } from './pricing';

describe('invoice pricing helpers', () => {
  it('suggests a shelf price from cost, margin and VAT', () => {
    // cost 100 excl. VAT, 25% margin → 133.33 before VAT → 154.67 with 16% VAT → 155 rounded up
    expect(suggestedPrice(100, 25, 16)).toBe(155);
    expect(suggestedPrice(100, 25, 16, false)).toBe(154.67);
    expect(suggestedPrice(100, 0, 0)).toBe(100);
    expect(suggestedPrice(null, 25, 16)).toBeNull();
    expect(suggestedPrice(100, 100, 16)).toBeNull();
  });

  it('works out the margin a price gives', () => {
    expect(marginOf(155, 100, 16)).toBe(25.2);
    expect(marginOf(116, 100, 16)).toBe(0);
  });

  it('adds VAT to a subtotal and finds the rate printed', () => {
    expect(vatAndTotal(145, 16)).toEqual({ vat: 23.2, total: 168.2 });
    expect(impliedRate(145, 9.06)).toBe(6.2);
    expect(impliedRate(0, 1)).toBeNull();
  });
});
