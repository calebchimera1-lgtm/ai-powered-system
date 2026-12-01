import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Bot, CheckCircle2, ExternalLink, PlugZap, Trash2, XCircle } from 'lucide-react';
import { useEffect, useState, type FormEvent } from 'react';

import { aiSettingsApi, type AISettings, type AISettingsInput, type AITestResult } from '@/api/assistant';
import { Alert } from '@/components/ui/Alert';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, PageHeader } from '@/components/ui/Card';
import { ConfirmDialog } from '@/components/ui/ConfirmDialog';
import { Checkbox, Input, Select } from '@/components/ui/Field';
import { Spinner } from '@/components/ui/Spinner';
import { useToast } from '@/components/ui/Toast';
import { errorMessage } from '@/lib/errors';

import { LocalModelHelp, ModelField } from './ModelField';

// A hint is either an actual model name ("claude-opus-5-5") or advice ("a Gemini model name").
function modelHint(hint?: string): string {
  if (!hint) return 'The exact model name from the service’s documentation.';
  if (!hint.includes(' ')) return `For example: ${hint}.`;
  return `Enter ${hint}.`;
}

const EFFORTS = [
  { value: 'low', label: 'Low: fastest and cheapest' },
  { value: 'medium', label: 'Medium (recommended)' },
  { value: 'high', label: 'High: more careful, slower' },
];

/** Choose the AI service (Claude, OpenAI, Gemini, OpenRouter, Groq, … or any
 * OpenAI-compatible address), its model and API key, without editing the server's files. */
export function AISettingsPage() {
  const toast = useToast();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ['ai-settings'], queryFn: aiSettingsApi.get });
  const [form, setForm] = useState<AISettingsInput>({ provider: 'anthropic', model: '', base_url: '', api_key: '', effort: 'medium', invoice_reading: true, allow_personal_keys: true, allow_personal_addresses: false });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [test, setTest] = useState<AITestResult | null>(null);
  const [confirmRemove, setConfirmRemove] = useState(false);

  // Start the form from what is in force now.
  useEffect(() => {
    const d = q.data;
    if (!d) return;
    setForm({
      provider: d.provider ?? 'anthropic',
      model: d.model ?? '',
      base_url: d.source === 'settings page' ? d.base_url ?? '' : '',
      api_key: '',
      effort: d.effort ?? 'medium',
      invoice_reading: d.invoice_reading,
      allow_personal_keys: d.allow_personal_keys,
      allow_personal_addresses: d.allow_personal_addresses,
    });
  }, [q.data]);

  const d = q.data;
  const provider = d?.providers.find((p) => p.id === form.provider);
  const isCustom = form.provider === 'custom';
  const keyKept = d?.source === 'settings page' && d.key_saved && d.provider === form.provider;

  const validate = (): boolean => {
    const e: Record<string, string> = {};
    if (!form.model.trim()) e.model = 'Enter the model name the service expects.';
    if (isCustom && !form.base_url?.trim()) e.base_url = 'Enter the service’s address, e.g. https://example.com/v1';
    if (form.base_url && !/^https?:\/\/[^\s/]+/.test(form.base_url.trim())) e.base_url = 'The address must start with https:// (or http:// on your own network).';
    if (provider?.needs_key && !form.api_key?.trim() && !keyKept) e.api_key = `Enter the API key from ${provider.label}.`;
    setErrors(e);
    return Object.keys(e).length === 0;
  };

  const body = (): AISettingsInput => ({ ...form, model: form.model.trim(), base_url: form.base_url?.trim() || null, api_key: form.api_key?.trim() || null });

  const save = async (ev: FormEvent) => {
    ev.preventDefault();
    if (!validate()) return;
    setSaving(true);
    try {
      const saved = await aiSettingsApi.save(body());
      qc.setQueryData(['ai-settings'], saved);
      await qc.invalidateQueries({ queryKey: ['assistant'] });
      toast.success('AI settings saved', `${saved.provider_label} · ${saved.model}. The assistant uses it from now on.`);
    } catch (e) {
      toast.error('Could not save', errorMessage(e));
    } finally {
      setSaving(false);
    }
  };

  const runTest = async () => {
    if (!validate()) return;
    setTesting(true);
    setTest(null);
    try {
      setTest(await aiSettingsApi.test(body()));
    } catch (e) {
      setTest({ ok: false, message: errorMessage(e), model: null, milliseconds: null });
    } finally {
      setTesting(false);
    }
  };

  const remove = async () => {
    try {
      const out = await aiSettingsApi.remove();
      qc.setQueryData(['ai-settings'], out);
      await qc.invalidateQueries({ queryKey: ['assistant'] });
      toast.success('Saved settings removed', out.source ? 'The server’s .env settings apply again.' : 'The AI features are now off.');
    } catch (e) {
      toast.error('Could not remove', errorMessage(e));
    } finally {
      setConfirmRemove(false);
    }
  };

  return (
    <>
      <PageHeader
        title="AI settings"
        description="Choose the AI service that powers the accounting assistant and invoice reading: Claude, OpenAI, Google Gemini, OpenRouter and many others, or any service with an OpenAI-compatible API. Use an API key from that service's website."
      />
      {q.isLoading && <div className="flex justify-center py-12"><Spinner label="Loading…" /></div>}
      {q.isError && <Alert tone="error">Could not load the AI settings: {errorMessage(q.error)}</Alert>}
      {d && (
        <div className="space-y-4">
          <Current d={d} />
          {d.key_unreadable && (
            <Alert tone="warning">The saved API key can no longer be read because the server’s secret changed. Enter the key again and save.</Alert>
          )}
          <Card title="AI service" description="Settings saved here take effect immediately, for everyone. The key is stored encrypted and is never shown again.">
            <form onSubmit={save} className="grid gap-4 md:grid-cols-2" noValidate>
              <Select
                label="Service"
                value={form.provider}
                options={d.providers.map((p) => ({ value: p.id, label: p.label }))}
                onChange={(e) => { setForm({ ...form, provider: e.target.value, base_url: '', api_key: '' }); setErrors({}); setTest(null); }}
                hint={provider?.key_url ? <a className="inline-flex items-center gap-1 text-brand-700 underline" href={provider.key_url} target="_blank" rel="noopener noreferrer">Get an API key from {provider.label.split(' (')[0]} <ExternalLink className="h-3 w-3" aria-hidden /></a> : 'Any service whose API follows OpenAI’s chat completions format.'}
              />
              <ModelField
                value={form.model}
                onChange={(v) => setForm({ ...form, model: v })}
                error={errors.model}
                hint={`${modelHint(provider?.model_hint)} Use a model that can read images if you want invoice reading.`}
                find={() => aiSettingsApi.models({ ...body(), model: form.model.trim() })}
              />
              <Input
                label={provider?.needs_key === false ? 'API key (if the service needs one)' : 'API key'}
                type="password"
                required={provider?.needs_key && !keyKept}
                value={form.api_key ?? ''}
                onChange={(e) => setForm({ ...form, api_key: e.target.value })}
                error={errors.api_key}
                hint={keyKept ? `A key ending ${d.key_hint} is saved. Leave empty to keep it.` : 'Paste the key. It is stored encrypted on the server and never shown again.'}
                autoComplete="new-password"
                spellCheck={false}
              />
              <Input
                label={isCustom ? 'Service address (API base URL)' : 'Service address (optional)'}
                required={isCustom}
                value={form.base_url ?? ''}
                onChange={(e) => setForm({ ...form, base_url: e.target.value })}
                error={errors.base_url}
                placeholder={provider?.base_url || 'https://…/v1'}
                hint={isCustom ? 'For example a company gateway, vLLM, LocalAI, or another provider’s OpenAI-compatible URL.' : provider?.base_url ? `Leave empty to use ${provider.base_url}.` : 'Leave empty to use Anthropic’s own address.'}
                autoComplete="off"
              />
              <LocalModelHelp provider={form.provider} />
              {form.provider === 'anthropic' && (
                <Select label="How hard Claude thinks" value={form.effort} options={EFFORTS} onChange={(e) => setForm({ ...form, effort: e.target.value })} />
              )}
              <div className="md:col-span-2">
                <Checkbox
                  label="Read scanned supplier invoices with this AI"
                  description="Needs a model that can read images. If the AI cannot read an invoice, the built-in OCR reads it instead."
                  checked={form.invoice_reading}
                  onChange={(e) => setForm({ ...form, invoice_reading: e.target.checked })}
                />
              </div>
              <fieldset className="space-y-2 rounded-lg border border-gray-200 p-3 md:col-span-2">
                <legend className="px-1 text-sm font-medium text-gray-900">Staff’s own AI keys</legend>
                <Checkbox
                  label="Let staff use their own AI key for their assistant questions"
                  description="Each person can then choose a service and enter their own key under My account → My AI service; their questions are billed to their key. Invoice reading always uses the settings above."
                  checked={!!form.allow_personal_keys}
                  onChange={(e) => setForm({ ...form, allow_personal_keys: e.target.checked })}
                />
                <Checkbox
                  label="Also allow local models and own addresses (Ollama, LM Studio, any address)"
                  description="Only allow this if you trust your staff: the server will connect to whatever address they enter, including computers on your own network."
                  checked={!!form.allow_personal_addresses}
                  disabled={!form.allow_personal_keys}
                  onChange={(e) => setForm({ ...form, allow_personal_addresses: e.target.checked })}
                />
              </fieldset>
              {test && (
                <div className="md:col-span-2">
                  <Alert tone={test.ok ? 'success' : 'error'}>
                    {test.message}
                    {test.ok && test.milliseconds != null && ` (${(test.milliseconds / 1000).toFixed(1)} s)`}
                  </Alert>
                </div>
              )}
              <div className="flex flex-wrap gap-2 md:col-span-2">
                <Button type="submit" loading={saving}>Save</Button>
                <Button type="button" variant="secondary" icon={<PlugZap className="h-4 w-4" />} loading={testing} onClick={runTest}>Test connection</Button>
                {d.source === 'settings page' && (
                  <Button type="button" variant="ghost" icon={<Trash2 className="h-4 w-4" />} onClick={() => setConfirmRemove(true)}>Remove saved settings</Button>
                )}
              </div>
            </form>
          </Card>
          <p className="text-xs text-gray-500">
            The shop pays the AI service for what it uses, on the account the key belongs to. Questions, attached receipts and the shop records needed to answer them are sent to the service you choose; the privacy notice names it automatically.
          </p>
        </div>
      )}
      <ConfirmDialog
        open={confirmRemove}
        title="Remove the saved AI settings?"
        message="The saved key is deleted. If the server’s .env file has AI settings, those apply again; otherwise the AI features switch off."
        confirmLabel="Remove"
        onConfirm={remove}
        onCancel={() => setConfirmRemove(false)}
      />
    </>
  );
}

function Current({ d }: { d: AISettings }) {
  if (!d.source) {
    return <Alert tone="info">The AI features are off. Choose a service below, enter its API key and save.</Alert>;
  }
  return (
    <Card bodyClassName="flex flex-wrap items-center gap-3">
      <Bot className="h-5 w-5 text-brand-700" aria-hidden />
      <span className="text-sm">
        In use: <strong>{d.provider_label}</strong> · model <code className="rounded bg-gray-100 px-1">{d.model}</code>
        {d.key_hint && <> · key {d.key_hint}</>}
      </span>
      <Badge tone={d.source === 'settings page' ? 'green' : 'gray'}>
        {d.source === 'settings page' ? 'Set on this page' : 'From the server’s .env file'}
      </Badge>
      {d.invoice_reading ? (
        <span className="inline-flex items-center gap-1 text-xs text-gray-600"><CheckCircle2 className="h-3.5 w-3.5 text-green-600" aria-hidden /> reads invoices</span>
      ) : (
        <span className="inline-flex items-center gap-1 text-xs text-gray-600"><XCircle className="h-3.5 w-3.5 text-gray-400" aria-hidden /> invoices read by OCR</span>
      )}
    </Card>
  );
}
