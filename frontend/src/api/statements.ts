import { api } from './client';
import type { Page, UserBrief } from './types';

export interface StatementImport {
  id: number;
  file_name: string;
  file_type: 'csv' | 'xlsx' | 'pdf';
  status: 'QUEUED' | 'RUNNING' | 'DONE' | 'FAILED';
  rows_total: number;
  rows_done: number;
  imported: number;
  duplicates: number;
  flagged: number;
  matched: number;
  unmatched: number;
  cash_in: string;
  cash_out: string;
  problems: { row: number; receipt: string; reason: string }[] | null;
  error: string | null;
  uploaded_by: UserBrief;
  created_at: string;
  finished_at: string | null;
}

export interface MpesaTransaction {
  id: number;
  receipt_no: string;
  completed_at: string;
  details: string;
  direction: 'IN' | 'OUT';
  amount: string;
  balance: string | null;
  category: 'CUSTOMER_PAYMENT' | 'SUPPLIER_PAYMENT' | 'CHARGE' | 'OTHER';
  match_status: 'MATCHED' | 'UNMATCHED';
  sale_id: number | null;
  supplier_id: number | null;
  import_id: number;
}

export const statementsApi = {
  upload: (file: File, onProgress?: (pct: number) => void) => {
    const form = new FormData();
    form.append('file', file);
    return api
      .post<StatementImport>('/mpesa-statements', form, {
        timeout: 300_000,
        onUploadProgress: (e) => e.total && onProgress?.(Math.round((e.loaded / e.total) * 100)),
      })
      .then((r) => r.data);
  },
  list: (page = 1) =>
    api.get<Page<StatementImport>>('/mpesa-statements', { params: { page, page_size: 10 } }).then((r) => r.data),
  get: (id: number) => api.get<StatementImport>(`/mpesa-statements/${id}`).then((r) => r.data),
  transactions: (q: { import_id?: number; direction?: string; category?: string; match_status?: string; page?: number }) =>
    api
      .get<Page<MpesaTransaction>>('/mpesa-statements/transactions', {
        params: Object.fromEntries(Object.entries({ page_size: 25, ...q }).filter(([, v]) => v !== '' && v !== undefined)),
      })
      .then((r) => r.data),
};
