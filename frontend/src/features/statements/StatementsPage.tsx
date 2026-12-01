import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query';
import clsx from 'clsx';
import { AlertTriangle, ArrowDownLeft, ArrowUpRight, CheckCircle2, Copy, FileSpreadsheet, FileUp, Link2, Loader2, XCircle } from 'lucide-react';
import { useEffect, useRef, useState, type DragEvent, type ReactNode } from 'react';

import { statementsApi, type MpesaTransaction, type StatementImport } from '@/api/statements';
import { useAuth } from '@/auth/AuthProvider';
import { PERM } from '@/auth/permissions';
import { Alert } from '@/components/ui/Alert';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, PageHeader } from '@/components/ui/Card';
import { DataTable, Pagination, type Column } from '@/components/ui/DataTable';
import { Select } from '@/components/ui/Field';
import { errorMessage } from '@/lib/errors';
import { formatDateTime, formatKES } from '@/lib/format';

const MAX_MB = 20;
const CATEGORY: Record<MpesaTransaction['category'], string> = {
  CUSTOMER_PAYMENT: 'Customer payment',
  SUPPLIER_PAYMENT: 'Supplier payment',
  CHARGE: 'Charge',
  OTHER: 'Other',
};
const working = (s?: StatementImport['status']) => s === 'QUEUED' || s === 'RUNNING';

export function StatementsPage() {
  const { can } = useAuth();
  const qc = useQueryClient();
  const fileRef = useRef<HTMLInputElement>(null);
  const [selected, setSelected] = useState<number | null>(null);
  const [progress, setProgress] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [filters, setFilters] = useState({ direction: '', category: '', match_status: '' });
  const [page, setPage] = useState(1);
  const canImport = can(PERM.EXPENSES_WRITE);

  const imports = useQuery({ queryKey: ['statements'], queryFn: () => statementsApi.list() });
  const currentId = selected ?? imports.data?.items[0]?.id ?? null;
  const current = useQuery({
    queryKey: ['statements', currentId],
    queryFn: () => statementsApi.get(currentId as number),
    enabled: currentId !== null,
    refetchInterval: (q) => (working(q.state.data?.status) ? 1000 : false),
  });
  const txns = useQuery({
    queryKey: ['statements', 'txns', currentId, filters, page, current.data?.status],
    queryFn: () => statementsApi.transactions({ import_id: currentId ?? undefined, ...filters, page }),
    enabled: currentId !== null && current.data?.status === 'DONE',
    placeholderData: keepPreviousData,
  });

  const send = async (file: File | undefined) => {
    if (!file) return;
    setError(null);
    if (file.size > MAX_MB * 1024 * 1024) return setError(`The file is larger than ${MAX_MB} MB.`);
    setProgress(0);
    try {
      const imp = await statementsApi.upload(file, setProgress);
      setSelected(imp.id);
      setPage(1);
      void qc.invalidateQueries({ queryKey: ['statements'] });
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setProgress(null);
      if (fileRef.current) fileRef.current.value = '';
    }
  };
  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setDragging(false);
    void send(e.dataTransfer.files[0]);
  };
  const imp = current.data;
  // When the import finishes, refresh the list of statements as well.
  useEffect(() => {
    if (imp && !working(imp.status)) void qc.invalidateQueries({ queryKey: ['statements'], exact: true });
  }, [imp?.status]); // eslint-disable-line react-hooks/exhaustive-deps

  const columns: Column<MpesaTransaction>[] = [
    { key: 'r', header: 'Receipt', render: (t) => <span className="font-mono text-xs">{t.receipt_no}</span> },
    { key: 't', header: 'Completed', hideOnMobile: true, render: (t) => <span className="whitespace-nowrap text-xs">{formatDateTime(t.completed_at)}</span> },
    { key: 'd', header: 'Details', render: (t) => <span className="block max-w-[18rem] truncate text-sm" title={t.details}>{t.details}</span> },
    { key: 'c', header: 'Type', hideOnMobile: true, render: (t) => <span className="text-xs">{CATEGORY[t.category]}</span> },
    { key: 'a', header: 'Amount', className: 'text-right', render: (t) => (
      <span className={clsx('inline-flex items-center gap-1 whitespace-nowrap tabular-nums', t.direction === 'IN' ? 'text-brand-700' : 'text-gray-800')}>
        {t.direction === 'IN' ? <ArrowDownLeft className="h-3.5 w-3.5" aria-label="Cash in" /> : <ArrowUpRight className="h-3.5 w-3.5" aria-label="Cash out" />}
        {formatKES(t.amount)}
      </span>
    ) },
    { key: 'm', header: 'Matched to', render: (t) => (
      t.match_status === 'MATCHED'
        ? <Badge tone="green">{t.sale_id ? `Sale #${t.sale_id}` : 'Supplier'}</Badge>
        : <Badge tone="amber">Unmatched</Badge>
    ) },
  ];

  return (
    <>
      <PageHeader
        title="M-Pesa statements"
        description="Upload the statement downloaded from the M-Pesa portal (CSV, Excel or PDF). Thousands of rows are read in the background: duplicates are skipped, failed transactions are set aside, and each payment is classified and matched to a sale or a supplier."
      />
      {canImport && (
        <div onDragOver={(e) => { e.preventDefault(); setDragging(true); }} onDragLeave={() => setDragging(false)} onDrop={onDrop}
          className={clsx('mb-6 rounded-xl border-2 border-dashed bg-white p-6 text-center', dragging ? 'border-brand-500 bg-brand-50' : 'border-gray-300')}>
          <FileSpreadsheet className="mx-auto h-10 w-10 text-brand-600" aria-hidden />
          <p className="mt-2 text-sm font-medium text-gray-900">Drop a statement here or choose a file</p>
          <p className="mt-1 text-xs text-gray-500">CSV, Excel (.xlsx) or PDF from the M-Pesa portal, up to {MAX_MB} MB. The same transaction is never stored twice, so overlapping statements are safe.</p>
          <Button className="mt-4" variant="secondary" icon={<FileUp className="h-4 w-4" />} loading={progress !== null} onClick={() => fileRef.current?.click()}>Choose statement</Button>
          <input ref={fileRef} type="file" accept=".csv,.xlsx,.pdf,text/csv,application/pdf,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" className="sr-only" aria-label="Statement file" onChange={(e) => void send(e.target.files?.[0])} />
          {progress !== null && <p className="mt-2 text-xs text-gray-500">Uploading… {progress}%</p>}
          {error && <div className="mt-3 text-left"><Alert tone="error">{error}</Alert></div>}
        </div>
      )}

      {imp && (
        <Card title={imp.file_name} description={`Uploaded ${formatDateTime(imp.created_at)} by ${imp.uploaded_by.full_name}`}
          actions={(imports.data?.items.length ?? 0) > 1 && (
            <select aria-label="Choose a statement" className="h-9 rounded-lg border border-gray-300 bg-white px-2 text-sm" value={imp.id}
              onChange={(e) => { setSelected(Number(e.target.value)); setPage(1); }}>
              {imports.data!.items.map((i) => <option key={i.id} value={i.id}>{i.file_name} · {formatDateTime(i.created_at)}</option>)}
            </select>
          )}>
          {working(imp.status) && (
            <div role="status" aria-live="polite">
              <p className="flex items-center gap-2 text-sm font-medium text-gray-800"><Loader2 className="h-4 w-4 animate-spin" />Reading {imp.rows_total ? `row ${imp.rows_done.toLocaleString()} of ${imp.rows_total.toLocaleString()}` : 'the statement'}… you can keep working meanwhile.</p>
              <div className="mt-3 h-2 overflow-hidden rounded-full bg-gray-100"><div className="h-full bg-brand-600 transition-all" style={{ width: `${imp.rows_total ? (imp.rows_done / imp.rows_total) * 100 : 5}%` }} /></div>
            </div>
          )}
          {imp.status === 'FAILED' && <Alert tone="error">{imp.error ?? 'The statement could not be read.'}</Alert>}
          {imp.status === 'DONE' && (
            <div className="space-y-4">
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
                <Stat label="Rows read" value={imp.rows_total.toLocaleString()} />
                <Stat label="Imported" value={imp.imported.toLocaleString()} icon={<CheckCircle2 className="h-4 w-4 text-brand-600" />} />
                <Stat label="Duplicates skipped" value={imp.duplicates.toLocaleString()} icon={<Copy className="h-4 w-4 text-gray-500" />} />
                <Stat label="Set aside to check" value={imp.flagged.toLocaleString()} icon={<AlertTriangle className="h-4 w-4 text-amber-600" />} />
                <Stat label="Matched" value={imp.matched.toLocaleString()} icon={<Link2 className="h-4 w-4 text-brand-600" />} />
                <Stat label="Unmatched" value={imp.unmatched.toLocaleString()} icon={<XCircle className="h-4 w-4 text-amber-600" />} />
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                <div className="rounded-lg bg-brand-50 px-4 py-3"><p className="text-xs text-brand-800">Cash in</p><p className="text-lg font-semibold tabular-nums text-brand-900">{formatKES(imp.cash_in)}</p></div>
                <div className="rounded-lg bg-gray-100 px-4 py-3"><p className="text-xs text-gray-600">Cash out</p><p className="text-lg font-semibold tabular-nums text-gray-900">{formatKES(imp.cash_out)}</p></div>
              </div>
              {imp.problems && imp.problems.length > 0 && (
                <details className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm">
                  <summary className="cursor-pointer font-medium text-amber-900">{imp.flagged} rows set aside (not completed, or unreadable)</summary>
                  <ul className="mt-2 max-h-40 space-y-0.5 overflow-y-auto text-xs text-amber-900">
                    {imp.problems.map((p) => <li key={`${p.row}-${p.receipt}`}>Row {p.row} · <span className="font-mono">{p.receipt}</span>: {p.reason}</li>)}
                  </ul>
                </details>
              )}
              <p className="text-xs text-gray-500">Finished {imp.finished_at ? formatDateTime(imp.finished_at) : ''}.</p>
            </div>
          )}
        </Card>
      )}

      {imp?.status === 'DONE' && (
        <Card className="mt-6" title="Transactions" bodyClassName="p-0">
          <div className="grid gap-3 border-b border-gray-100 p-4 sm:grid-cols-3 sm:px-5">
            <Select label="Direction" value={filters.direction} onChange={(e) => { setFilters({ ...filters, direction: e.target.value }); setPage(1); }} placeholder="All" options={[{ value: 'IN', label: 'Cash in' }, { value: 'OUT', label: 'Cash out' }]} />
            <Select label="Type" value={filters.category} onChange={(e) => { setFilters({ ...filters, category: e.target.value }); setPage(1); }} placeholder="All" options={Object.entries(CATEGORY).map(([value, label]) => ({ value, label }))} />
            <Select label="Match" value={filters.match_status} onChange={(e) => { setFilters({ ...filters, match_status: e.target.value }); setPage(1); }} placeholder="All" options={[{ value: 'MATCHED', label: 'Matched' }, { value: 'UNMATCHED', label: 'Unmatched' }]} />
          </div>
          <DataTable caption="M-Pesa transactions" columns={columns} rows={txns.data?.items ?? []} rowKey={(t) => t.id} loading={txns.isFetching && !txns.data} emptyTitle="No transactions" />
          {txns.data && txns.data.pages > 1 && <div className="px-4 py-3 sm:px-5"><Pagination page={txns.data.page} pages={txns.data.pages} total={txns.data.total} pageSize={txns.data.page_size} onPageChange={setPage} /></div>}
        </Card>
      )}
      {!imp && !imports.isLoading && !canImport && <Alert tone="info">No statements have been imported yet.</Alert>}
    </>
  );
}

function Stat({ label, value, icon }: { label: string; value: string; icon?: ReactNode }) {
  return (
    <div className="rounded-lg border border-gray-200 px-3 py-2.5">
      <p className="flex items-center gap-1.5 text-xs text-gray-500">{icon}{label}</p>
      <p className="mt-0.5 text-lg font-semibold tabular-nums text-gray-900">{value}</p>
    </div>
  );
}
