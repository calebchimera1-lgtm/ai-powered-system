import { describe, expect, it } from 'vitest';

import { speakable } from './voice';

describe('speakable', () => {
  it('reads tables, lists and amounts as plain words', () => {
    const text = 'Here:\n\n| Product | Price |\n|---|---|\n| **Sugar** | KES 245.00 |\n\n- Total: KES 1,250.50';
    const out = speakable(text);
    expect(out).not.toMatch(/[|*]/);
    expect(out).toContain('245.00 shillings');
    expect(out).toContain('Total: 1,250.50 shillings');
  });
});
