import { useQuery, useQueryClient } from '@tanstack/react-query';
import clsx from 'clsx';
import { AlertTriangle, ArrowLeft, Calculator, Check, CheckCircle2, Plus, RefreshCw, Trash2, UserPlus, XCircle, ZoomIn, ZoomOut } from 'lucide-react';
import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';

import { invoicesApi, type Invoice, type InvoiceFlag } from '@/api/invoices';
import type { Product } from '@/api/types';
import { useAuth } from '@/auth/AuthProvider';
import { PERM } from '@/auth/permissions';
import { Alert } from '@/components/ui/Alert';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, PageHeader } from '@/components/ui/Card';
import { Input, Select, Textarea } from '@/components/ui/Field';
import { Modal } from '@/components/ui/Modal';
import { ProductPicker } from '@/components/ui/ProductPicker';
import { Spinner } from '@/components/ui/Spinner';
import { useToast } from '@/components/ui/Toast';
import { useSupplierOptions } from '@/features/products/hooks';
import { errorMessage } from '@/lib/errors';
import { formatDate, formatDateTime, formatKES } from '@/lib/format';

import { ArchiveStatus } from './ArchiveStatus';
import {
  LOW_CONFIDENCE, MATCH_LABEL, NEW_SUPPLIER, STATUS_LABEL, STATUS_TONE, VAT_RATES, approvalProblems, blankLine,
  costExclVat, draftFrom, dueFrom, isWorking, lineAmount, printedVatRate, profitOf, sellingPrice, todayISO,
  toReviewInput, totalsCheck, vatFigures, type Draft, type DraftLine, type ProfitBasis,
} from './review';

/** How the expected profit is applied to the lines (one setting for the whole invoice). */
interface Pricing {
  basis: ProfitBasis;
  roundTo: number;
}

export function InvoiceReviewPage() {
  const id = Number(useParams().id);
  const query = useQuery({
    queryKey: ['invoice', id],
    queryFn: () => invoicesApi.get(id),
    refetchInterval: (q) => (q.state.data && isWorking(q.state.data.status) ? 1500 : false),
  });
  if (query.isLoading) return <div className="flex justify-center py-20"><Spinner label="Loading…" /></div>;
  if (query.isError || !query.data) return <Alert tone="error">{errorMessage(query.error)}</Alert>;
  const inv = query.data;
  return (
    <>
      <PageHeader
        title={inv.invoice_number ? `Invoice ${inv.invoice_number}` : 'Scanned invoice'}
        description={`${inv.original_filename} · uploaded ${formatDateTime(inv.created_at)} by ${inv.uploaded_by.full_name}`}
        actions={<Link to="/purchasing/invoices" className="inline-flex items-center gap-1 py-1.5 text-sm font-medium text-gray-600 hover:text-gray-900"><ArrowLeft className="h-4 w-4" />All invoices</Link>}
      />
      {isWorking(inv.status) ? (
        <Card>
          <div className="flex flex-col items-center gap-3 py-12 text-center">
            <Spinner label="" />
            <p className="font-medium text-gray-900">{STATUS_LABEL[inv.status]}</p>
            <p className="max-w-sm text-sm text-gray-500">Straightening the photo, reading the text and matching products. This usually takes a few seconds.</p>
            {inv.status === 'QUEUED' && Date.now() - new Date(inv.created_at).getTime() > 90_000 && (
              <div className="max-w-md text-left">
                <Alert tone="warning">
                  This invoice has been waiting for over a minute. The background worker that reads
                  invoices may not be running: start the whole app with <code>docker compose up -d</code>
                  (or <code>python -m app.workers.runner</code> when running the backend by hand).
                </Alert>
              </div>
            )}
          </div>
        </Card>
      ) : (
        // Keyed by id + status so a finished read or an approval starts from the server's copy.
        <Review key={`${inv.id}-${inv.status}`} inv={inv} />
      )}
    </>
  );
}

function DocumentImage({ inv }: { inv: Invoice }) {
  const [page, setPage] = useState(1);
  const [zoom, setZoom] = useState(false);
  const blob = useQuery({
    queryKey: ['invoice', inv.id, 'page', page],
    queryFn: () => invoicesApi.pageBlob(inv.id, page),
    staleTime: Infinity,
    retry: false,
  });
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    if (!blob.data) return;
    const u = URL.createObjectURL(blob.data);
    setUrl(u);
    return () => URL.revokeObjectURL(u);
  }, [blob.data]);

  return (
    <Card title="Document" bodyClassName="p-0"
      actions={
        <>
          {inv.page_count > 1 && Array.from({ length: inv.page_count }, (_, i) => (
            <Button key={i} size="sm" variant={page === i + 1 ? 'primary' : 'secondary'} onClick={() => setPage(i + 1)}>{i + 1}</Button>
          ))}
          <Button size="sm" variant="ghost" onClick={() => setZoom((z) => !z)} aria-label={zoom ? 'Fit to width' : 'Zoom in'} icon={zoom ? <ZoomOut className="h-4 w-4" /> : <ZoomIn className="h-4 w-4" />} />
        </>
      }>
      <div className={clsx('max-h-[75vh] overflow-auto bg-gray-100', zoom && 'cursor-zoom-out')}>
        {blob.isError ? (
          <p className="p-6 text-sm text-gray-500">The page image is not available.</p>
        ) : url ? (
          <img src={url} alt={`Page ${page} of the uploaded invoice, as straightened for reading`} onClick={() => setZoom((z) => !z)}
            className={clsx('mx-auto block', zoom ? 'max-w-none' : 'w-full cursor-zoom-in')} style={zoom ? { width: '200%' } : undefined} />
        ) : <div className="flex justify-center py-20"><Spinner label="Loading page…" /></div>}
      </div>
      {inv.processing_steps && (
        <p className="border-t border-gray-100 px-4 py-2 text-xs text-gray-500">
          {(inv.ocr_engine === 'claude-vision' || inv.ocr_engine === 'ai-vision') && <span className="mr-1 inline-flex items-center rounded bg-brand-50 px-1.5 py-0.5 font-medium text-brand-800">AI-generated: check every field against the paper</span>}
          Read with {inv.ocr_engine === 'pdf-text' ? 'the PDF text (no OCR needed)' : inv.ocr_engine === 'claude-vision' ? 'AI (Claude vision)' : inv.ocr_engine === 'ai-vision' ? 'AI vision (see the steps below for the model)' : 'OCR'}
          {inv.processing_ms !== null && ` in ${(inv.processing_ms / 1000).toFixed(1)} s`}
          {inv.processing_steps.length > 0 && ` · ${inv.processing_steps.join('; ')}`}
        </p>
      )}
    </Card>
  );
}

function FlagList({ flags }: { flags: InvoiceFlag[] }) {
  if (flags.length === 0) return null;
  const blocking = flags.filter((f) => f.severity === 'error');
  return (
    <div className={clsx('rounded-xl border p-4', blocking.length ? 'border-red-200 bg-red-50' : 'border-amber-200 bg-amber-50')} role="status">
      <p className={clsx('flex items-center gap-2 text-sm font-semibold', blocking.length ? 'text-red-800' : 'text-amber-900')}>
        <AlertTriangle className="h-4 w-4" aria-hidden />
        {flags.length === 1 ? '1 thing to check' : `${flags.length} things to check`}
      </p>
      <ul className="mt-2 list-disc space-y-1 pl-6 text-sm text-gray-800">
        {flags.map((f, i) => <li key={i}>{f.message}</li>)}
      </ul>
    </div>
  );
}

function Review({ inv }: { inv: Invoice }) {
  const { can, canAny } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const suppliers = useSupplierOptions();
  const canAddSupplier = can(PERM.SUPPLIERS_WRITE);
  const canPrice = can(PERM.PRODUCTS_WRITE);
  const fromServer = (x: Invoice) => withStandardRate(draftFrom(x, { canAddSupplier }));
  const [draft, setDraft] = useState<Draft>(() => fromServer(inv));
  const [newSupplierName, setNewSupplierName] = useState(inv.printed_supplier?.name ?? '');
  const [autoVat, setAutoVat] = useState(false);
  const [otherRate, setOtherRate] = useState(() => !!draft.vat_rate && !VAT_RATES.some((r) => r.value === draft.vat_rate));
  const [pricing, setPricing] = useState<Pricing>({ basis: 'markup', roundTo: 1 });
  const [profit, setProfit] = useState('25');
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState<null | 'save' | 'approve' | 'reject' | 'reprocess'>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [rejectOpen, setRejectOpen] = useState(false);
  const [rejectNote, setRejectNote] = useState('');

  const editable = (inv.status === 'NEEDS_REVIEW' || inv.status === 'FAILED') && canAny(PERM.INVOICES_UPLOAD, PERM.INVOICES_APPROVE);
  const canApprove = can(PERM.INVOICES_APPROVE);
  const conf = inv.field_confidences ?? {};
  const flags = inv.flags ?? [];
  const lineFlags = (i: number) => flags.filter((f) => f.item === i);
  const headerFlags = flags.filter((f) => f.item === null || f.item === undefined);

  // With "work out VAT automatically" on, VAT and the total follow the subtotal, rate and lines.
  const recompute = (d: Draft, on = autoVat): Draft => {
    if (!on || d.vat_rate.trim() === '') return d;
    const f = vatFigures(d, Number(d.vat_rate));
    return f ? { ...d, ...f } : d;
  };
  const set = (patch: Partial<Draft>) => { setDraft((d) => recompute({ ...d, ...patch })); setDirty(true); };
  const setLine = (key: string, patch: Partial<DraftLine>) => {
    setDraft((d) => recompute({ ...d, lines: d.lines.map((l) => (l.key === key ? { ...l, ...patch } : l)) }));
    setDirty(true);
  };
  const calculateVat = () => {
    const f = vatFigures(draft, Number(draft.vat_rate));
    if (f) set(f);
  };

  const refresh = (next: Invoice) => {
    qc.setQueryData(['invoice', inv.id], next);
    void qc.invalidateQueries({ queryKey: ['invoices'] });
  };

  const save = async (): Promise<Invoice | null> => {
    setError(null);
    try {
      let body = toReviewInput(draft);
      if (draft.supplier_id === NEW_SUPPLIER) {
        // Add the printed supplier first (or link the one that already has this name/PIN).
        const withSupplier = await invoicesApi.addSupplier(inv.id, { name: newSupplierName.trim() || null });
        void qc.invalidateQueries({ queryKey: ['suppliers'] });
        body = { ...body, supplier_id: withSupplier.supplier?.id ?? null };
        toast.success('Supplier added', withSupplier.supplier?.name);
      }
      const next = await invoicesApi.save(inv.id, body);
      setDirty(false);
      return next;
    } catch (e) {
      setError(errorMessage(e));
      return null;
    }
  };

  const onSave = async () => {
    setBusy('save');
    const next = await save();
    setBusy(null);
    if (next) {
      // Re-key from the saved copy (new line ids, refreshed checks).
      setDraft(fromServer(next));
      qc.setQueryData(['invoice', inv.id], next);
      toast.success('Changes saved');
    }
  };

  const onApprove = async () => {
    setBusy('approve');
    const saved = await save();
    if (!saved) { setBusy(null); setConfirmOpen(false); return; }
    try {
      const done = await invoicesApi.approve(inv.id);
      toast.success('Invoice approved and goods received into stock');
      void qc.invalidateQueries({ queryKey: ['products'] });
      void qc.invalidateQueries({ queryKey: ['purchases'] });
      refresh(done);
      window.scrollTo({ top: 0, behavior: 'smooth' });
    } catch (e) {
      qc.setQueryData(['invoice', inv.id], saved);
      setDraft(fromServer(saved));
      setError(errorMessage(e));
    } finally {
      setBusy(null);
      setConfirmOpen(false);
    }
  };

  const onReject = async () => {
    setBusy('reject');
    try {
      refresh(await invoicesApi.reject(inv.id, rejectNote.trim()));
      window.scrollTo({ top: 0, behavior: 'smooth' });
      toast.success('Invoice rejected');
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(null);
      setRejectOpen(false);
    }
  };

  const onReprocess = async () => {
    setBusy('reprocess');
    try {
      refresh(await invoicesApi.reprocess(inv.id));
    } catch (e) {
      setError(errorMessage(e));
      setBusy(null);
    }
  };

  // The server's warnings describe the line as last saved; once the reviewer edits it they
  // may no longer apply (the client-side checks below cover the edited values).
  const changedSinceRead = (l: DraftLine) => {
    const saved = inv.items.find((i) => i.id === l.id);
    return !saved || saved.product?.id !== l.product?.id || Number(saved.quantity) !== Number(l.quantity) || Number(saved.unit_price) !== Number(l.unit_price);
  };
  const problems = [
    ...(draft.supplier_id === NEW_SUPPLIER && newSupplierName.trim().length < 2 ? ['Type the new supplier’s name.'] : []),
    ...approvalProblems(draft),
  ];
  const check = totalsCheck(draft);
  const low = (field: string) => editable && conf[field] !== undefined && conf[field] < LOW_CONFIDENCE;
  const hint = (field: string) => (low(field) ? 'Not read clearly: check against the document' : undefined);
  const lowCls = (field: string) => (low(field) ? '!border-amber-400 !bg-amber-50' : undefined);
  const printedName = inv.printed_supplier?.name ?? inv.extracted_supplier_name;
  const offerNew = editable && canAddSupplier && !inv.supplier;
  const newLabel = newSupplierName.trim() || printedName;
  const supplierOptions = [
    ...(offerNew ? [{ value: NEW_SUPPLIER, label: newLabel ? `+ Add “${newLabel}” as a new supplier` : '+ Add a new supplier…' }] : []),
    ...(suppliers.data ?? []).map((s) => ({ value: String(s.id), label: s.name })),
  ];
  const chosenSupplier = (suppliers.data ?? []).find((s) => String(s.id) === draft.supplier_id);
  const terms = chosenSupplier?.payment_terms_days ?? (draft.supplier_id === NEW_SUPPLIER ? 30 : null);
  const printedDate = typeof inv.original_fields?.invoice_date === 'string' ? inv.original_fields.invoice_date : null;
  const printedRate = printedVatRate(draft);
  const rateChoice = otherRate ? 'other' : draft.vat_rate;
  const rateOptions = [
    ...VAT_RATES,
    { value: 'other', label: printedRate !== null && !VAT_RATES.some((r) => Math.abs(Number(r.value) - printedRate) < 0.05) ? `Other rate (printed figures: ${printedRate}%)` : 'Other rate…' },
  ];
  const newPrices = draft.lines.filter((l) => l.product && l.selling_price.trim() !== '' && Number(l.selling_price) !== Number(l.product.selling_price ?? NaN)).length;
  const applyProfit = () => {
    const pct = Number(profit);
    if (profit.trim() === '' || Number.isNaN(pct)) return;
    set({
      lines: draft.lines.map((l) => {
        const cost = costExclVat(l, draft.prices_include_vat);
        if (!l.product || cost === null) return l;
        const price = sellingPrice(cost, pct, pricing.basis, Number(l.product.vat_rate), pricing.roundTo);
        return price === null ? l : { ...l, selling_price: price.toFixed(2), profit_percent: String(pct) };
      }),
    });
  };
  const receivedTotal = draft.lines.reduce((acc, l) => {
    const c = costExclVat(l, draft.prices_include_vat);
    const q = Number(l.quantity);
    return acc + (c !== null && q > 0 ? c * q : 0);
  }, 0);

  return (
    <div className="grid gap-6 xl:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
      <div className="xl:sticky xl:top-4 xl:self-start">
        <DocumentImage inv={inv} />
      </div>

      <div className="min-w-0 space-y-4">
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={STATUS_TONE[inv.status]}>{STATUS_LABEL[inv.status]}</Badge>
          {inv.reviewed_by && <span className="text-sm text-gray-600">by {inv.reviewed_by.full_name}, {formatDateTime(inv.reviewed_at)}</span>}
          {inv.purchase_id && <Link className="text-sm font-medium text-brand-700 hover:underline" to={`/purchasing/receipts/${inv.purchase_id}`}>View goods-received note</Link>}
          <ArchiveStatus inv={inv} canRetry={canApprove} />
        </div>
        {inv.review_note && <Alert tone="info">Note: {inv.review_note}</Alert>}
        {inv.status === 'FAILED' && <Alert tone="error">The document could not be read{inv.error_message ? `: ${inv.error_message}` : '.'} You can type the details in by hand below, or reject it.</Alert>}
        {inv.quality && inv.quality.problems.length > 0 && editable && (
          <Alert tone="warning">{inv.quality.problems.join(' ')} If the values below look wrong, a clearer photo will read better.</Alert>
        )}
        {editable && <FlagList flags={headerFlags} />}
        {error && <Alert tone="error">{error}</Alert>}

        <Card title="Invoice details">
          <fieldset disabled={!editable} className="grid gap-4 sm:grid-cols-2">
            <div className="sm:col-span-2">
              <Select label="Supplier" required value={draft.supplier_id} onChange={(e) => set({ supplier_id: e.target.value })}
                options={supplierOptions} placeholder="Choose the supplier"
                hint={printedName ? `Printed: ${printedName}${inv.kra_pin ? ` · PIN ${inv.kra_pin}` : ''}` : hint('supplier')}
                className={lowCls('supplier')} />
              {draft.supplier_id === NEW_SUPPLIER && (
                <div className="mt-2 rounded-lg border border-brand-200 bg-brand-50/60 p-3 text-sm">
                  <p className="flex items-center gap-1.5 font-medium text-brand-900"><UserPlus className="h-4 w-4" aria-hidden />This supplier is added to your supplier list when you save or approve</p>
                  <div className="mt-2 grid gap-2 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-end">
                    <Input label="Supplier name" required value={newSupplierName} autoFocus={!printedName} onChange={(e) => { setNewSupplierName(e.target.value); setDirty(true); }} maxLength={150} />
                    <p className="text-xs text-gray-600 sm:pb-2.5">
                      {[inv.printed_supplier?.kra_pin && `PIN ${inv.printed_supplier.kra_pin}`, inv.printed_supplier?.phone && `Tel ${inv.printed_supplier.phone}`, inv.printed_supplier?.address].filter(Boolean).join(' · ') || 'Other details can be added later under Suppliers.'}
                    </p>
                  </div>
                  <p className="mt-1 text-xs text-gray-500">If a supplier with this name or KRA PIN already exists, the invoice is linked to it instead of adding a duplicate.</p>
                </div>
              )}
              {!inv.supplier && printedName && !canAddSupplier && editable && (
                <p className="mt-1 text-xs text-gray-500">“{printedName}” is not in your supplier list. Someone who manages suppliers can add it.</p>
              )}
            </div>
            <Input label="Invoice number" required value={draft.invoice_number} onChange={(e) => set({ invoice_number: e.target.value })} hint={hint('invoice_number')} className={lowCls('invoice_number')} />
            <div>
              <Input label="Invoice date" type="date" value={draft.invoice_date} max="2100-12-31" onChange={(e) => set({ invoice_date: e.target.value })} hint={hint('invoice_date')} className={lowCls('invoice_date')} />
              {editable && (
                <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-xs">
                  <button type="button" className="font-medium text-brand-700 hover:underline" onClick={() => set({ invoice_date: todayISO() })}>Today</button>
                  {printedDate && printedDate !== draft.invoice_date && (
                    <button type="button" className="font-medium text-brand-700 hover:underline" onClick={() => set({ invoice_date: printedDate })}>As printed ({formatDate(printedDate)})</button>
                  )}
                </div>
              )}
            </div>
            <div>
              <Input label="Payment due date" type="date" value={draft.due_date} max="2100-12-31" onChange={(e) => set({ due_date: e.target.value })} hint="Optional. When the supplier expects payment." />
              {editable && terms !== null && draft.invoice_date && (
                <button type="button" className="mt-1 text-xs font-medium text-brand-700 hover:underline" onClick={() => set({ due_date: dueFrom(draft.invoice_date, terms) })}>
                  {terms === 0 ? 'Due on the invoice date' : `${terms} days after the invoice date (supplier’s terms)`}
                </button>
              )}
            </div>
            <label className="flex items-start gap-2 self-end pb-2 text-sm text-gray-700">
              <input type="checkbox" className="mt-0.5 h-4 w-4 rounded border-gray-300 text-brand-600" checked={draft.prices_include_vat} onChange={(e) => set({ prices_include_vat: e.target.checked })} />
              <span>Line prices include VAT<span className="block text-xs text-gray-500">Stock costs are recorded without VAT.</span></span>
            </label>

            <div className="grid gap-3 rounded-lg border border-gray-200 p-3 sm:col-span-2 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto] sm:items-end">
              <div className={otherRate ? undefined : 'sm:col-span-2'}>
              <Select label="VAT rate" value={rateChoice} options={rateOptions} placeholder="Choose the VAT rate"
                onChange={(e) => {
                  if (e.target.value === 'other') { setOtherRate(true); set({ vat_rate: printedRate !== null ? String(printedRate) : draft.vat_rate }); }
                  else { setOtherRate(false); set({ vat_rate: e.target.value }); }
                }}
                hint={printedRate !== null ? `The printed figures work out at ${printedRate}%.` : 'Used to work out the VAT and the total.'} />
              </div>
              {otherRate && (
                <Input label="Rate (%)" inputMode="decimal" value={draft.vat_rate} onChange={(e) => set({ vat_rate: e.target.value.replace(/[^\d.]/g, '') })} />
              )}
              <Button type="button" variant="secondary" icon={<Calculator className="h-4 w-4" />} disabled={draft.vat_rate.trim() === '' || autoVat} onClick={calculateVat}>Calculate VAT</Button>
              <label className="flex items-center gap-2 text-sm text-gray-700 sm:col-span-3">
                <input type="checkbox" className="h-4 w-4 rounded border-gray-300 text-brand-600" checked={autoVat} disabled={draft.vat_rate.trim() === ''}
                  onChange={(e) => { setAutoVat(e.target.checked); if (e.target.checked) { setDraft((d) => recompute(d, true)); setDirty(true); } }} />
                Work out VAT and the total automatically
                <span className="text-xs text-gray-500">({draft.prices_include_vat ? 'taken out of the total' : 'added to the subtotal'}; uses the lines when it is empty)</span>
              </label>
            </div>

            <Input label="Subtotal (KES)" inputMode="decimal" value={draft.subtotal} onChange={(e) => set({ subtotal: e.target.value })} hint={hint('subtotal')} className={lowCls('subtotal')} readOnly={autoVat && draft.prices_include_vat} />
            <Input label="VAT (KES)" inputMode="decimal" value={draft.tax_total} onChange={(e) => set({ tax_total: e.target.value })} hint={autoVat ? 'Worked out from the rate' : hint('tax_total')} className={lowCls('tax_total')} readOnly={autoVat} />
            <Input label="Total (KES)" inputMode="decimal" value={draft.grand_total} onChange={(e) => set({ grand_total: e.target.value })} hint={autoVat && !draft.prices_include_vat ? 'Subtotal + VAT' : hint('grand_total')} className={lowCls('grand_total')} readOnly={autoVat && !draft.prices_include_vat} />
          </fieldset>
        </Card>

        <Card title={`Lines (${draft.lines.length})`} description={editable ? 'Each line needs a product from your catalogue. Fix any number that does not match the document.' : undefined}
          actions={editable && <Button size="sm" variant="secondary" icon={<Plus className="h-4 w-4" />} onClick={() => set({ lines: [...draft.lines, blankLine()] })}>Add line</Button>}
          bodyClassName="p-0">
          {editable && canPrice && draft.lines.length > 0 && (
            <div className="flex flex-wrap items-end gap-3 border-b border-gray-100 bg-gray-50 px-4 py-3 sm:px-5">
              <label className="text-xs font-medium text-gray-600">Expected profit
                <span className="relative mt-1 block w-24">
                  <input inputMode="decimal" aria-label="Expected profit percentage" value={profit} onChange={(e) => setProfit(e.target.value.replace(/[^\d.]/g, ''))}
                    className="h-9 w-full rounded-lg border border-gray-300 px-2 pr-7 text-right text-sm tabular-nums focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/30" />
                  <span aria-hidden className="pointer-events-none absolute right-2 top-1/2 -translate-y-1/2 text-xs text-gray-400">%</span>
                </span>
              </label>
              <label className="text-xs font-medium text-gray-600">of
                <select aria-label="Profit worked out on" value={pricing.basis} onChange={(e) => setPricing({ ...pricing, basis: e.target.value as ProfitBasis })}
                  className="mt-1 block h-9 rounded-lg border border-gray-300 bg-white px-2 text-sm">
                  <option value="markup">the cost (markup)</option>
                  <option value="margin">the selling price (margin)</option>
                </select>
              </label>
              <label className="text-xs font-medium text-gray-600">Round to
                <select aria-label="Round selling prices to" value={pricing.roundTo} onChange={(e) => setPricing({ ...pricing, roundTo: Number(e.target.value) })}
                  className="mt-1 block h-9 rounded-lg border border-gray-300 bg-white px-2 text-sm">
                  <option value={0}>the cent</option>
                  <option value={1}>nearest KES 1</option>
                  <option value={5}>nearest KES 5</option>
                  <option value={10}>nearest KES 10</option>
                </select>
              </label>
              <Button size="sm" variant="secondary" icon={<Calculator className="h-4 w-4" />} onClick={applyProfit} disabled={profit.trim() === ''}>Set selling prices</Button>
              {draft.lines.some((l) => l.selling_price) && (
                <Button size="sm" variant="ghost" onClick={() => set({ lines: draft.lines.map((l) => ({ ...l, selling_price: '', profit_percent: '' })) })}>Clear</Button>
              )}
              <p className="w-full text-xs text-gray-500">Selling prices include VAT and are worked out from each line’s stock cost (before VAT). They replace the shelf price when the invoice is approved; leave a line empty to keep its price.</p>
            </div>
          )}
          {draft.lines.length === 0 && <p className="p-5 text-sm text-gray-500">No lines were read. Add them by hand.</p>}
          <ol className="divide-y divide-gray-100">
            {draft.lines.map((l, idx) => (
              <LineRow key={l.key} line={l} index={idx} editable={editable} pricesIncludeVat={draft.prices_include_vat} pricing={pricing} canPrice={canPrice}
                flags={l.id !== null && !changedSinceRead(l) ? lineFlags(idx) : []} onChange={(p) => setLine(l.key, p)}
                onRemove={() => set({ lines: draft.lines.filter((x) => x.key !== l.key) })} />
            ))}
          </ol>
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-gray-100 px-4 py-3 text-sm sm:px-5">
            <span className="text-gray-600">Lines add up to <strong className="tabular-nums text-gray-900">{formatKES(check.sum)}</strong></span>
            {check.matches === true && <span className="inline-flex items-center gap-1 text-brand-700"><CheckCircle2 className="h-4 w-4" />Matches the {check.expectedLabel.toLowerCase()}</span>}
            {check.matches === false && <span className="inline-flex items-center gap-1 text-amber-700"><AlertTriangle className="h-4 w-4" />{check.expectedLabel} on the invoice is {formatKES(check.expected)}</span>}
          </div>
        </Card>

        {editable && (
          <div className="sticky bottom-0 z-10 -mx-4 border-t border-gray-200 bg-white/95 px-4 py-3 backdrop-blur sm:mx-0 sm:rounded-xl sm:border">
            {problems.length > 0 && canApprove && (
              <p className="mb-2 text-xs text-gray-600"><span className="font-medium">Before approving:</span> {problems.slice(0, 3).join(' ')}{problems.length > 3 && ` (+${problems.length - 3} more)`}</p>
            )}
            <div className="flex flex-wrap items-center gap-2">
              {canApprove && <Button icon={<Check className="h-4 w-4" />} disabled={problems.length > 0 || busy !== null} onClick={() => setConfirmOpen(true)}>Approve and receive</Button>}
              <Button variant="secondary" onClick={onSave} loading={busy === 'save'} disabled={!dirty || busy !== null}>Save changes</Button>
              <div className="ml-auto flex gap-2">
                {can(PERM.INVOICES_UPLOAD) && <Button variant="ghost" size="sm" icon={<RefreshCw className="h-4 w-4" />} onClick={onReprocess} loading={busy === 'reprocess'} disabled={busy !== null}
                  title="Read the document again, e.g. after adding the supplier or a product">Read again</Button>}
                {canApprove && <Button variant="ghost" size="sm" icon={<XCircle className="h-4 w-4" />} onClick={() => setRejectOpen(true)} disabled={busy !== null}>Reject</Button>}
              </div>
            </div>
          </div>
        )}
      </div>

      {confirmOpen && (
        <Modal open onClose={() => setConfirmOpen(false)} title="Receive this delivery into stock?" busy={busy === 'approve'}
          footer={<><Button variant="secondary" onClick={() => setConfirmOpen(false)} disabled={busy === 'approve'}>Cancel</Button><Button onClick={onApprove} loading={busy === 'approve'}>Approve and receive</Button></>}>
          <div className="space-y-3 text-sm text-gray-700">
            <p>{draft.lines.length} {draft.lines.length === 1 ? 'line' : 'lines'} from <strong>{draft.supplier_id === NEW_SUPPLIER ? `${newSupplierName.trim() || printedName} (new supplier)` : supplierOptions.find((s) => s.value === draft.supplier_id)?.label}</strong>, invoice <strong>{draft.invoice_number}</strong>, will be added to stock at a cost of <strong className="tabular-nums">{formatKES(receivedTotal)}</strong> before VAT.</p>
            <p>Average costs and supplier prices update, and a goods-received note is created. This cannot be undone from here; mistakes are corrected with a stock adjustment.</p>
            {newPrices > 0 && <p>The shelf price of <strong>{newPrices} {newPrices === 1 ? 'product' : 'products'}</strong> changes to the new selling price shown on its line.</p>}
          </div>
        </Modal>
      )}
      {rejectOpen && (
        <Modal open onClose={() => setRejectOpen(false)} title="Reject this invoice?" busy={busy === 'reject'}
          footer={<><Button variant="secondary" onClick={() => setRejectOpen(false)}>Cancel</Button><Button variant="danger" onClick={onReject} loading={busy === 'reject'} disabled={!rejectNote.trim()}>Reject</Button></>}>
          <Textarea label="Reason" required value={rejectNote} onChange={(e) => setRejectNote(e.target.value)} placeholder="e.g. Duplicate of an invoice already received; not our delivery" maxLength={500} rows={3} />
        </Modal>
      )}
    </div>
  );
}

function LineRow({ line: l, index, editable, pricesIncludeVat, pricing, canPrice, flags, onChange, onRemove }: {
  line: DraftLine; index: number; editable: boolean; pricesIncludeVat: boolean; pricing: Pricing; canPrice: boolean; flags: InvoiceFlag[];
  onChange: (p: Partial<DraftLine>) => void; onRemove: () => void;
}) {
  const [changing, setChanging] = useState(false);
  const amount = lineAmount(l);
  const printed = l.line_total.trim() === '' ? null : Number(l.line_total);
  const mismatch = amount !== null && printed !== null && Math.abs(amount - printed) > 1;
  const cost = costExclVat(l, pricesIncludeVat);
  const lowConf = editable && l.id !== null && l.confidence < LOW_CONFIDENCE && l.match_method !== 'MANUAL';
  const pick = (p: Product) => {
    onChange({ product: { id: p.id, name: p.name, sku: p.sku, unit_of_measure: p.unit_of_measure, tracks_expiry: p.tracks_expiry, vat_rate: p.vat_rate, purchase_price: p.purchase_price ?? null, selling_price: p.selling_price }, suggested: false, match_method: 'MANUAL', selling_price: '', profit_percent: '' });
    setChanging(false);
  };
  const lineNo = index + 1;

  return (
    <li className={clsx('px-4 py-4 sm:px-5', (l.suggested || !l.product) && editable && 'bg-amber-50/40')}>
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-xs font-medium uppercase tracking-wide text-gray-500">Line {lineNo}{l.item_code && ` · code ${l.item_code}`}</p>
          {editable ? (
            <input aria-label={`Line ${lineNo} description as printed`} value={l.description} onChange={(e) => onChange({ description: e.target.value })}
              className="mt-0.5 w-full rounded border border-transparent bg-transparent px-1 py-1.5 font-mono text-sm text-gray-900 hover:border-gray-200 focus:border-brand-500 focus:outline-none" placeholder="Description as printed" />
          ) : <p className="mt-0.5 font-mono text-sm text-gray-900">{l.description}</p>}
        </div>
        {editable && <Button variant="ghost" size="sm" onClick={onRemove} aria-label={`Remove line ${lineNo}`} icon={<Trash2 className="h-4 w-4" />} />}
      </div>

      {/* Product */}
      <div className="mt-2">
        {l.product && !changing ? (
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="font-medium text-gray-900">{l.product.name}</span>
            <span className="text-xs text-gray-500">{l.product.sku}</span>
            {l.suggested ? (
              <Badge tone="amber">Suggested{l.match_score !== null && ` (${Math.round(l.match_score)}%)`}</Badge>
            ) : <Badge tone={l.match_method === 'MANUAL' ? 'blue' : 'green'}>{MATCH_LABEL[l.match_method] ?? l.match_method}</Badge>}
            {editable && l.suggested && <Button size="sm" icon={<Check className="h-4 w-4" />} onClick={() => onChange({ suggested: false })}>Confirm</Button>}
            {editable && <Button size="sm" variant="ghost" onClick={() => setChanging(true)}>Change</Button>}
          </div>
        ) : editable ? (
          <div className="max-w-md">
            <ProductPicker label={`Product for line ${lineNo}`} placeholder="Search the catalogue for this product" showPrice={false} onPick={pick} autoFocus={changing} />
            {changing && <button type="button" className="mt-1 text-xs text-gray-500 hover:underline" onClick={() => setChanging(false)}>Keep {l.product?.name}</button>}
          </div>
        ) : <span className="text-sm text-gray-500">No product</span>}
      </div>

      {/* Numbers */}
      <fieldset disabled={!editable} className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-4">
        <NumberField label="Quantity" name={`Line ${lineNo} quantity`} value={l.quantity} onChange={(v) => onChange({ quantity: v })} flagged={lowConf} suffix={l.product?.unit_of_measure} />
        <NumberField label={pricesIncludeVat ? 'Unit price (incl. VAT)' : 'Unit price'} name={`Line ${lineNo} unit price`} value={l.unit_price} onChange={(v) => onChange({ unit_price: v })} flagged={lowConf} />
        <NumberField label="Line total" name={`Line ${lineNo} total`} value={l.line_total} onChange={(v) => onChange({ line_total: v })} flagged={mismatch} />
        {l.product?.tracks_expiry ? (
          <label className="text-xs font-medium text-gray-600">Expiry date<span className="text-red-600">*</span>
            <input type="date" aria-label={`Line ${lineNo} expiry date`} value={l.expiry_date} onChange={(e) => onChange({ expiry_date: e.target.value })} className="mt-1 h-9 w-full rounded-lg border border-gray-300 px-2 text-sm" />
          </label>
        ) : (
          <div className="text-xs text-gray-600">
            <span className="font-medium">Stock cost / unit</span>
            <p className="mt-2 tabular-nums text-sm text-gray-900">{cost !== null ? formatKES(cost) : '—'}<span className="text-xs text-gray-500"> excl. VAT</span></p>
          </div>
        )}
      </fieldset>
      {l.product && (canPrice || l.selling_price) && (
        <SellingPrice line={l} label={`Line ${lineNo}`} cost={cost} pricing={pricing} editable={editable && canPrice} onChange={onChange} />
      )}
      {mismatch && <p className="mt-2 text-xs text-amber-700">{l.quantity} × {l.unit_price} = {formatKES(amount)}, but the line total says {formatKES(printed)}. Check the numbers against the document.</p>}
      {editable && flags.filter((f) => f.code !== 'LINE_ARITHMETIC').map((f, i) => <p key={i} className="mt-1 text-xs text-amber-700">{f.message}</p>)}
      {l.raw_text && <p className="mt-2 truncate font-mono text-[11px] text-gray-400" title={l.raw_text}>Read as: {l.raw_text}</p>}
    </li>
  );
}

function NumberField({ label, name, value, onChange, flagged, suffix }: { label: string; name: string; value: string; onChange: (v: string) => void; flagged?: boolean; suffix?: string }) {
  return (
    <label className="text-xs font-medium text-gray-600">
      {label}
      <span className="relative mt-1 block">
        <input inputMode="decimal" aria-label={name} value={value} onChange={(e) => onChange(e.target.value.replace(/[^\d.]/g, ''))}
          className={clsx('h-9 w-full rounded-lg border px-2 text-right text-sm tabular-nums focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/30 disabled:bg-gray-50',
            flagged ? 'border-amber-400 bg-amber-50' : 'border-gray-300', suffix && 'pr-10')} />
        {suffix && <span aria-hidden className="pointer-events-none absolute right-2 top-1/2 -translate-y-1/2 text-[11px] text-gray-400">{suffix}</span>}
      </span>
    </label>
  );
}

/** Per line: the current shelf price, and the new one worked out from the profit (or typed). */
function SellingPrice({ line: l, label: lineNo, cost, pricing, editable, onChange }: {
  line: DraftLine; label: string; cost: number | null; pricing: Pricing; editable: boolean; onChange: (p: Partial<DraftLine>) => void;
}) {
  const product = l.product!;
  const vat = Number(product.vat_rate);
  const current = product.selling_price != null ? Number(product.selling_price) : null;
  const typed = l.selling_price.trim() === '' ? null : Number(l.selling_price);
  const belowCost = typed !== null && cost !== null && typed / (1 + vat / 100) < cost;
  const currentProfit = current !== null && cost !== null ? profitOf(cost, current, pricing.basis, vat) : null;
  const fromProfit = (v: string) => {
    const pct = Number(v);
    const price = v.trim() === '' || cost === null ? null : sellingPrice(cost, pct, pricing.basis, vat, pricing.roundTo);
    onChange({ profit_percent: v, selling_price: price === null ? '' : price.toFixed(2) });
  };
  const fromPrice = (v: string) => {
    const p = profitOf(cost ?? NaN, Number(v), pricing.basis, vat);
    onChange({ selling_price: v, profit_percent: v.trim() === '' || p === null ? '' : String(p) });
  };
  return (
    <div className="mt-3 rounded-lg bg-gray-50 px-3 py-2">
      <div className="flex flex-wrap items-end gap-3">
        <div className="text-xs text-gray-600">
          <span className="font-medium">Shelf price now</span>
          <p className="mt-1.5 text-sm tabular-nums text-gray-900">
            {current !== null ? formatKES(current) : '—'}
            {currentProfit !== null && <span className="text-xs text-gray-500"> ({currentProfit}% {pricing.basis})</span>}
          </p>
        </div>
        {editable ? (
          <>
            <label className="text-xs font-medium text-gray-600">Profit %
              <input inputMode="decimal" aria-label={`${lineNo} profit percentage`} value={l.profit_percent} disabled={cost === null}
                onChange={(e) => fromProfit(e.target.value.replace(/[^\d.-]/g, ''))}
                className="mt-1 block h-9 w-20 rounded-lg border border-gray-300 px-2 text-right text-sm tabular-nums focus:border-brand-500 focus:outline-none disabled:bg-gray-100" />
            </label>
            <label className="text-xs font-medium text-gray-600">New selling price (incl. VAT)
              <input inputMode="decimal" aria-label={`${lineNo} new selling price`} value={l.selling_price} placeholder="Keep current"
                onChange={(e) => fromPrice(e.target.value.replace(/[^\d.]/g, ''))}
                className={clsx('mt-1 block h-9 w-36 rounded-lg border px-2 text-right text-sm tabular-nums focus:border-brand-500 focus:outline-none', belowCost ? 'border-red-400 bg-red-50' : 'border-gray-300')} />
            </label>
          </>
        ) : typed !== null && (
          <div className="text-xs text-gray-600">
            <span className="font-medium">New selling price</span>
            <p className="mt-1.5 text-sm tabular-nums text-gray-900">{formatKES(typed)}{l.profit_percent && <span className="text-xs text-gray-500"> ({l.profit_percent}%)</span>}</p>
          </div>
        )}
      </div>
      {belowCost && <p className="mt-1 text-xs text-red-700">This is below the stock cost of {formatKES(cost)} before VAT: the product would sell at a loss.</p>}
      {editable && cost === null && <p className="mt-1 text-xs text-gray-500">Enter the unit price first to work out a selling price from the profit.</p>}
    </div>
  );
}

/** Pick the standard VAT rate the printed figures match, so VAT can be worked out at once. */
function withStandardRate(d: Draft): Draft {
  if (d.vat_rate) return d;
  const printed = printedVatRate(d);
  if (printed === null) return { ...d, vat_rate: d.tax_total.trim() === '' ? '16' : '' };
  const match = VAT_RATES.find((r) => Math.abs(Number(r.value) - printed) <= 0.5);
  return match ? { ...d, vat_rate: match.value } : d;
}
