import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { suppliersApi } from '@/api/catalog';
import * as client from '@/api/client';
import { invoicesApi } from '@/api/invoices';
import { makeUser, renderWithProviders } from '@/test/utils';

import { makeInvoice } from './fixtures';
import { InvoiceReviewPage } from './InvoiceReviewPage';
import { checkFile } from './InvoicesPage';

vi.mock('@/api/invoices', () => ({
  invoicesApi: { get: vi.fn(), pageBlob: vi.fn(), save: vi.fn(), approve: vi.fn(), reject: vi.fn(), reprocess: vi.fn(), addSupplier: vi.fn() },
}));
vi.mock('@/api/catalog', () => ({
  suppliersApi: { list: vi.fn() },
  productsApi: { list: vi.fn(), lookup: vi.fn() },
}));

function renderPage(role: 'inventory_officer' | 'cashier' = 'inventory_officer') {
  vi.spyOn(client, 'refreshAccessToken').mockResolvedValue({ access_token: 't', token_type: 'bearer', expires_in: 900, user: makeUser(role) });
  return renderWithProviders(
    <Routes><Route path="/purchasing/invoices/:id" element={<InvoiceReviewPage />} /></Routes>,
    { route: '/purchasing/invoices/5' },
  );
}

describe('InvoiceReviewPage', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    globalThis.URL.createObjectURL = vi.fn(() => 'blob:page');
    globalThis.URL.revokeObjectURL = vi.fn();
    vi.mocked(invoicesApi.pageBlob).mockResolvedValue(new Blob(['x'], { type: 'image/png' }));
    vi.mocked(suppliersApi.list).mockResolvedValue({ items: [{ id: 3, name: 'Nairobi Wholesale (Demo)' }], total: 1, page: 1, page_size: 100, pages: 1 } as never);
  });

  it('highlights unclear fields and requires the suggested product to be confirmed', async () => {
    vi.mocked(invoicesApi.get).mockResolvedValue(makeInvoice());
    renderPage();
    const number = await screen.findByLabelText(/invoice number/i);
    expect(number).toHaveValue('INV-1');
    expect(screen.getByText(/not read clearly/i)).toBeInTheDocument(); // confidence 0.62
    expect(await screen.findByRole('img', { name: /page 1/i })).toHaveAttribute('src', 'blob:page');
    expect(screen.getByText(/Suggested \(76%\)/)).toBeInTheDocument();
    const approve = screen.getByRole('button', { name: /approve and receive/i });
    expect(approve).toBeDisabled();
    expect(screen.getByText(/confirm the suggested product/i)).toBeInTheDocument();
    expect(screen.getByText(/matches the subtotal/i)).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Confirm' }));
    expect(approve).toBeEnabled();
  });

  it('adds the printed supplier on save and works out the VAT', async () => {
    const inv = makeInvoice({
      supplier: null, extracted_supplier_name: 'East Repair Inc.', kra_pin: null, subtotal: '145.00', tax_total: '9.06', grand_total: '154.06',
      printed_supplier: { name: 'East Repair Inc.', kra_pin: null, phone: '0712 345 678', address: '1912 Harvest Lane' },
    });
    vi.mocked(invoicesApi.get).mockResolvedValue(inv);
    vi.mocked(invoicesApi.addSupplier).mockResolvedValue({ ...inv, supplier: { id: 9, name: 'East Repair Inc.' } });
    vi.mocked(invoicesApi.save).mockResolvedValue({ ...inv, supplier: { id: 9, name: 'East Repair Inc.' } });
    renderPage();

    const supplier = await screen.findByRole('combobox', { name: /^Supplier/ });
    expect(supplier).toHaveValue('new');
    expect(screen.getByText(/added to your supplier list when you save/i)).toBeInTheDocument();
    expect(screen.getByText(/Tel 0712 345 678/)).toBeInTheDocument();

    // The printed figures are 6.25%: choose 16% and calculate.
    expect(screen.getByText(/work out at 6.25%/)).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText('VAT rate'), '16');
    await userEvent.click(screen.getByRole('button', { name: /calculate vat/i }));
    expect(screen.getByLabelText('VAT (KES)')).toHaveValue('23.20');
    expect(screen.getByLabelText('Total (KES)')).toHaveValue('168.20');

    await userEvent.click(screen.getByRole('button', { name: 'Today' }));
    await userEvent.click(screen.getByRole('button', { name: /save changes/i }));
    await waitFor(() => expect(invoicesApi.save).toHaveBeenCalled());
    expect(invoicesApi.addSupplier).toHaveBeenCalledWith(5, { name: 'East Repair Inc.' });
    expect(vi.mocked(invoicesApi.save).mock.calls[0]![1]).toMatchObject({ supplier_id: 9, vat_rate: '16', tax_total: '23.20', grand_total: '168.20' });
  });

  it('sets selling prices from the expected profit', async () => {
    const inv = makeInvoice({ items: [{ ...makeInvoice().items[0]!, suggested: false, product: { ...makeInvoice().items[0]!.product!, selling_price: '300.00' } }] });
    vi.mocked(invoicesApi.get).mockResolvedValue(inv);
    vi.mocked(invoicesApi.save).mockResolvedValue(inv);
    renderPage();
    await screen.findByLabelText(/invoice number/i);
    expect(screen.getByText(/Shelf price now/)).toBeInTheDocument();
    // cost 245 before VAT, 25% markup = 306.25, + 16% VAT = 355.25 -> nearest KES 1 = 355
    await userEvent.click(screen.getByRole('button', { name: /set selling prices/i }));
    expect(screen.getByLabelText('Line 1 new selling price')).toHaveValue('355.00');
    expect(screen.getByLabelText('Line 1 profit percentage')).toHaveValue('25');
    await userEvent.clear(screen.getByLabelText('Line 1 new selling price'));
    await userEvent.type(screen.getByLabelText('Line 1 new selling price'), '200');
    expect(screen.getByText(/sell at a loss/)).toBeInTheDocument();
  });

  it('saves the corrections, then approves', async () => {
    const inv = makeInvoice();
    vi.mocked(invoicesApi.get).mockResolvedValue(inv);
    vi.mocked(invoicesApi.save).mockResolvedValue(inv);
    vi.mocked(invoicesApi.approve).mockResolvedValue({ ...inv, status: 'APPROVED', purchase_id: 44 });
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Confirm' }));
    const qty = screen.getByLabelText('Line 1 quantity');
    await userEvent.clear(qty);
    await userEvent.type(qty, '10');
    expect(screen.getByText(/but the line total says/i)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /approve and receive/i }));
    expect(await screen.findByText(/receive this delivery into stock/i)).toBeInTheDocument();
    const dialogButtons = screen.getAllByRole('button', { name: /approve and receive/i });
    await userEvent.click(dialogButtons.at(-1)!);
    await waitFor(() => expect(invoicesApi.approve).toHaveBeenCalledWith(5));
    const body = vi.mocked(invoicesApi.save).mock.calls[0]![1];
    expect(body.items[0]).toMatchObject({ id: 11, product_id: 1, quantity: '10', confirm_product: true });
    expect(await screen.findByText('View goods-received note')).toHaveAttribute('href', '/purchasing/receipts/44');
  });

  it('is read-only once approved', async () => {
    vi.mocked(invoicesApi.get).mockResolvedValue(makeInvoice({ status: 'APPROVED', purchase_id: 44 }));
    renderPage();
    expect(await screen.findByLabelText(/invoice number/i)).toBeDisabled();
    expect(screen.queryByRole('button', { name: /approve/i })).not.toBeInTheDocument();
  });

  it('shows progress while the document is being read', async () => {
    vi.mocked(invoicesApi.get).mockResolvedValue(makeInvoice({ status: 'PROCESSING', items: [] }));
    renderPage();
    expect(await screen.findByText('Reading…')).toBeInTheDocument();
  });
});

describe('upload pre-check', () => {
  const file = (type: string, size: number) => new File([new Uint8Array(size)], 'x', { type });
  it('accepts photos and PDFs up to 10 MB only', () => {
    expect(checkFile(file('image/jpeg', 100))).toBeNull();
    expect(checkFile(file('application/pdf', 100))).toBeNull();
    expect(checkFile(file('text/plain', 100))).toMatch(/photo/);
    expect(checkFile(file('image/png', 11 * 1024 * 1024))).toMatch(/10 MB/);
    expect(checkFile(file('image/png', 0))).toMatch(/empty/);
  });
});
