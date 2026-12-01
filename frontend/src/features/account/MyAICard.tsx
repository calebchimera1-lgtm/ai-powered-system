import { useQuery, useQueryClient } from '@tanstack/react-query';
import { ExternalLink, PlugZap, Trash2 } from 'lucide-react';
import { useEffect, useState, type FormEvent } from 'react';

import { myAiApi, type AITestResult, type MyAIInput } from '@/api/assistant';
import { Alert } from '@/components/ui/Alert';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { ConfirmDialog } from '@/components/ui/ConfirmDialog';
import { Checkbox, Input, Select } from '@/components/ui/Field';
import { Spinner } from '@/components/ui/Spinner';
import { useToast } from '@/components/ui/Toast';
import { LocalModelHelp, ModelField } from '@/features/admin/ModelField';
import { errorMessage } from '@/lib/errors';

/** Use your own AI key (or a model on your own computer) for your assistant questions. */
export function MyAICard() {
  const toast = useToast();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ['my-ai'], queryFn: myAiApi.get });
  const [form, setForm] = useState<MyAIInput>({ provider: 'openai', model: '', base_url: '', api_key: '', enabled: true });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [test, setTest] = useState<AITestResult | null>(null);
  const [confirmRemove, setConfirmRemove] = useState(false);

  useEffect(() => {
    const d = q.data;
    if (!d) return;
    setForm({
      provider: d.provider ?? d.providers[0]?.id ?? 'openai',
      model: d.model ?? '',
      base_url: d.base_url ?? '',
      api_key: '',
      enabled: d.saved ? d.enabled : true,
    });
  }, [q.data]);

  const d = q.data;
  const provider = d?.providers.find((p) => p.id === form.provider);
  const keyKept = !!d?.key_saved && d.provider === form.provider;
  const local = form.provider === 'ollama' || form.provider === 'lmstudio' || form.provider === 'custom';

  const body = (): MyAIInput => ({ ...form, model: form.model.trim(), base_url: form.base_url?.trim() || null, api_key: form.api_key?.trim() || null });
  const validate = (): boolean => {
    const e: Record<string, string> = {};
    if (!form.model.trim()) e.model = 'Enter the model name the service expects.';
    if (form.provider === 'custom' && !form.base_url?.trim()) e.base_url = 'Enter the service’s address, e.g. http://192.168.1.20:8000/v1';
    if (form.base_url && !/^https?:\/\/[^\s/]+/.test(form.base_url.trim())) e.base_url = 'The address must start with https:// (or http:// on your own network).';
    if (provider?.needs_key && !form.api_key?.trim() && !keyKept) e.api_key = `Enter your API key from ${provider.label}.`;
    setErrors(e);
    return Object.keys(e).length === 0;
  };

  const save = async (ev: FormEvent) => {
    ev.preventDefault();
    if (!validate()) return;
    setSaving(true);
    try {
      qc.setQueryData(['my-ai'], await myAiApi.save(body()));
      await qc.invalidateQueries({ queryKey: ['assistant'] });
      toast.success('Your AI service is saved', form.enabled ? 'The assistant answers your questions with it from now on.' : 'It is switched off; the shop’s AI is used.');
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
      setTest(await myAiApi.test(body()));
    } catch (e) {
      setTest({ ok: false, message: errorMessage(e), model: null, milliseconds: null });
    } finally {
      setTesting(false);
    }
  };

  const remove = async () => {
    try {
      qc.setQueryData(['my-ai'], await myAiApi.remove());
      await qc.invalidateQueries({ queryKey: ['assistant'] });
      toast.success('Your AI service is removed', 'The shop’s AI answers your questions again.');
    } catch (e) {
      toast.error('Could not remove', errorMessage(e));
    } finally {
      setConfirmRemove(false);
    }
  };

  return (
    <Card title="My AI service" description="Use your own API key from any AI service, or a model running on your own computer, for your questions to the accounting assistant. Your key is stored encrypted and never shown again.">
      {q.isLoading && <Spinner label="Loading…" />}
      {q.isError && <Alert tone="error">{errorMessage(q.error)}</Alert>}
      {d && !d.allowed && (
        <Alert tone="info">The administrator has not allowed personal AI keys. {d.shop ? `The assistant uses the shop’s AI (${d.shop.provider_label}).` : ''}</Alert>
      )}
      {d && d.allowed && (
        <form onSubmit={save} className="grid gap-4 md:grid-cols-2" noValidate>
          <div className="flex flex-wrap items-center gap-2 text-sm md:col-span-2">
            {d.in_use ? (
              <Badge tone="green">In use: {d.provider_label} · {d.model}</Badge>
            ) : (
              <span className="text-gray-600">{d.shop ? <>Now using the shop’s AI: <strong>{d.shop.provider_label}</strong> · {d.shop.model}</> : 'The shop has no AI service set up: add your own to use the assistant.'}</span>
            )}
          </div>
          {d.key_unreadable && <div className="md:col-span-2"><Alert tone="warning">Your saved key can no longer be read because the server’s secret changed. Enter it again and save.</Alert></div>}
          <Select
            label="Service"
            value={form.provider}
            options={d.providers.map((p) => ({ value: p.id, label: p.label }))}
            onChange={(e) => { setForm({ ...form, provider: e.target.value, base_url: '', api_key: '' }); setErrors({}); setTest(null); }}
            hint={provider?.key_url && !local
              ? <a className="inline-flex items-center gap-1 text-brand-700 underline" href={provider.key_url} target="_blank" rel="noopener noreferrer">Get an API key from {provider.label.split(' (')[0]} <ExternalLink className="h-3 w-3" aria-hidden /></a>
              : d.addresses_allowed ? undefined : 'Local models (Ollama, LM Studio) appear here when the administrator allows them.'}
          />
          <ModelField
            value={form.model}
            onChange={(v) => setForm({ ...form, model: v })}
            error={errors.model}
            hint={provider?.model_hint ? `For example: ${provider.model_hint}.` : undefined}
            find={() => myAiApi.models(body())}
          />
          <Input
            label={provider?.needs_key === false ? 'API key (if the service needs one)' : 'API key'}
            type="password"
            value={form.api_key ?? ''}
            onChange={(e) => setForm({ ...form, api_key: e.target.value })}
            error={errors.api_key}
            hint={keyKept ? `A key ending ${d.key_hint} is saved. Leave empty to keep it.` : 'Paste your key. It is billed to your own account with that service.'}
            autoComplete="new-password"
            spellCheck={false}
          />
          {d.addresses_allowed && (
            <Input
              label={form.provider === 'custom' ? 'Service address (API base URL)' : 'Service address (optional)'}
              value={form.base_url ?? ''}
              onChange={(e) => setForm({ ...form, base_url: e.target.value })}
              error={errors.base_url}
              placeholder={provider?.base_url || 'http://…/v1'}
              hint={provider?.base_url ? `Leave empty to use ${provider.base_url}.` : undefined}
              autoComplete="off"
            />
          )}
          {d.addresses_allowed && <LocalModelHelp provider={form.provider} />}
          <div className="md:col-span-2">
            <Checkbox label="Use my AI service for my questions" description="Untick to go back to the shop’s AI without deleting your settings." checked={form.enabled} onChange={(e) => setForm({ ...form, enabled: e.target.checked })} />
          </div>
          {test && <div className="md:col-span-2"><Alert tone={test.ok ? 'success' : 'error'}>{test.message}{test.ok && test.milliseconds != null && ` (${(test.milliseconds / 1000).toFixed(1)} s)`}</Alert></div>}
          <div className="flex flex-wrap gap-2 md:col-span-2">
            <Button type="submit" loading={saving}>Save</Button>
            <Button type="button" variant="secondary" icon={<PlugZap className="h-4 w-4" />} loading={testing} onClick={runTest}>Test connection</Button>
            {d.saved && <Button type="button" variant="ghost" icon={<Trash2 className="h-4 w-4" />} onClick={() => setConfirmRemove(true)}>Remove</Button>}
          </div>
          <p className="text-xs text-gray-500 md:col-span-2">Your questions, any receipt you attach and the shop records needed to answer them are sent to the service you choose. Scanned supplier invoices are always read with the shop’s settings.</p>
        </form>
      )}
      <ConfirmDialog
        open={confirmRemove}
        title="Remove your AI service?"
        message="Your saved key is deleted and the shop’s AI answers your questions again."
        confirmLabel="Remove"
        onConfirm={remove}
        onCancel={() => setConfirmRemove(false)}
      />
    </Card>
  );
}
