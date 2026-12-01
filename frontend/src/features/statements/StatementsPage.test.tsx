import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import * as client from '@/api/client';
import { statementsApi, type StatementImport } from '@/api/statements';
import { makeUser, renderWithProviders } from '@/test/utils';

import { StatementsPage } from './StatementsPage';

vi.mock('@/api/statements', () => ({ statementsApi: { upload: vi.fn(), list: vi.fn(), get: vi.fn(), transactions: vi.fn() } }));

const user = { id: 1, username: 'mgr', full_name: 'Brian Otieno (Manager)' };
const done: StatementImport = {
  id: 4, file_name: 'statement.csv', file_type: 'csv', status: 'DONE', rows_total: 3025, rows_done: 3025, imported: 2909,
  duplicates: 25, flagged: 91, matched: 2310, unmatched: 599, cash_in: '871200.00', cash_out: '402300.00',
  problems: [{ row: 12, receipt: 'TAB12CD34E', reason: 'status is Failed' }], error: null, uploaded_by: user,
  created_at: '2026-12-01T09:00:00Z', finished_at: '2026-12-01T09:00:20Z',
};

describe('StatementsPage', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(client, 'refreshAccessToken').mockResolvedValue({ access_token: 't', token_type: 'bearer', expires_in: 900,
      user: makeUser('store_manager', { permissions: ['finance:read', 'expenses:write'] }) });
  });

  it('uploads a statement and shows the import result and transactions', async () => {
    vi.mocked(statementsApi.list).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 10, pages: 1 });
    vi.mocked(statementsApi.upload).mockResolvedValue({ ...done, status: 'QUEUED', rows_done: 0 });
    vi.mocked(statementsApi.get).mockResolvedValue(done);
    vi.mocked(statementsApi.transactions).mockResolvedValue({
      items: [{ id: 1, receipt_no: 'TKX7Y2LM9P', completed_at: '2026-12-01T08:00:00Z', details: 'Customer Payment from 2547**', direction: 'IN', amount: '450.00', balance: null, category: 'CUSTOMER_PAYMENT', match_status: 'MATCHED', sale_id: 9135, supplier_id: null, import_id: 4 }],
      total: 1, page: 1, page_size: 25, pages: 1,
    });
    renderWithProviders(<StatementsPage />);
    const file = new File(['Receipt No.,Completion Time'], 'statement.csv', { type: 'text/csv' });
    await userEvent.upload(await screen.findByLabelText('Statement file'), file);
    await waitFor(() => expect(statementsApi.upload).toHaveBeenCalled());
    expect(await screen.findByText('2,909')).toBeInTheDocument(); // imported
    expect(screen.getByText('Duplicates skipped')).toBeInTheDocument();
    expect(screen.getByText(/91 rows set aside/)).toBeInTheDocument();
    expect(await screen.findByText('Sale #9135')).toBeInTheDocument();
  });
});
