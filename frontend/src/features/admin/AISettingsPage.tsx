import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CheckCircle2, KeyRound, ListRestart, PlugZap, Save, Trash2, XCircle } from 'lucide-react';
import { useEffect, useState, type FormEvent } from 'react';

import { aiSettingsApi, type AISettings, type SettingsApi } from '@/api/assistant';
import { Alert } from '@/components/ui/Alert';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, PageHeader } from '@/components/ui/Card';
import { ConfirmDialog } from '@/components/ui/ConfirmDialog';
import { Checkbox, Input, Select } from '@/components/ui/Field';
import { useToast } from '@/components/ui/Toast';
import { errorMessage } from '@/lib/errors';
import { formatDateTime } from '@/lib/format';

/** Where each provider hands out API keys, and a short note for the administrator. */
const HELP: Record<string, { url?: string; note: string }> = {
  openai: { url: 'https://platform.openai.com/api-keys', note: 'Create a key under API keys and add credit under Billing.' },
  gemini: { url: 'https://aistudio.google.com/apikey', note: 'Google AI Studio gives a free key with daily limits.' },
  anthropic: { url: 'https://console.anthropic.com/settings/keys', note: 'Create a key and add credit under Billing.' },
  groq: { url: 'https://console.groq.com/keys', note: 'Free key with rate limits; very fast open models.' },
  deepseek: { url: 'https://platform.deepseek.com/api_keys', note: 'Low-cost models. Most DeepSeek models cannot read pictures, so switch off invoice reading below or choose another provider for it.' },
  openrouter: { url: 'https://openrouter.ai/keys', note: 'One key for models from many companies, some free.' },
  mistral: { url: 'https://console.mistral.ai/api-keys', note: 'Create a key in the Mistral console.' },
  ollama: { url: 'https://ollama.com/download', note: 'Free models that run on this computer: no key, no internet, no cost per question. Install Ollama, download a model (for invoices, one that can read pictures), then press Load models. On another PC in the shop? Use its address, for example http://192.168.1.20:11434/v1.' },
  lmstudio: { url: 'https://lmstudio.ai', note: 'Free models on this computer with a simple window to download them. In LM Studio, start the local server, then press Load models. Another PC: http://<its address>:1234/v1.' },
  custom: { note: 'Any service with an OpenAI-compatible API, online (https://…) or on the shop’s network (http://192.168.…): enter its address (ending in /v1 for most), the key if it needs one, and the model name.' },
};

export function AISettingsPage() {
  const qc = useQueryClient();
  const toast = useToast();
  const settings = useQuery({ queryKey: ['ai-settings'], queryFn: aiSettingsApi.get });

  return (
    <>
      <PageHeader
        title="AI settings"
        description="Choose the AI service that powers the AI assistant and the reading of scanned invoices. Use an API key from any provider: OpenAI, Google Gemini, Anthropic Claude, Groq, DeepSeek, OpenRouter, Mistral, a model on this computer (Ollama) or any other OpenAI-compatible service."
      />
      {settings.error && <Alert tone="error">{errorMessage(settings.error)}</Alert>}
      {settings.data && (
        <AIProviderForm
          key={settings.data.updated_at ?? 'new'}
          saved={settings.data}
          api={aiSettingsApi}
          onSaved={(s) => {
            qc.setQueryData(['ai-settings'], s);
            void qc.invalidateQueries({ queryKey: ['assistant'] });
            void qc.invalidateQueries({ queryKey: ['store'] });
          }}
          toast={toast}
        />
      )}
    </>
  );
}

export function AIProviderForm({ saved, onSaved, toast, api, personal = false }: { saved: AISettings; onSaved: (s: AISettings) => void; toast: ReturnType<typeof useToast>; api: SettingsApi; personal?: boolean }) {
  const [provider, setProvider] = useState(saved.provider ?? 'openai');
  const preset = saved.presets.find((p) => p.id === provider);
  const [baseUrl, setBaseUrl] = useState(saved.base_url || preset?.base_url || '');
  const [model, setModel] = useState(saved.model);
  const [key, setKey] = useState('');
  const [reading, setReading] = useState(saved.ai_invoice_reading);
  const [models, setModels] = useState<string[]>([]);
  const [problem, setProblem] = useState<string | null>(null);
  const [confirmRemove, setConfirmRemove] = useState(false);
  const sameProvider = provider === saved.provider;

  useEffect(() => {
    // A different provider: start from its own address and forget the model list.
    if (!sameProvider) {
      setBaseUrl(saved.presets.find((p) => p.id === provider)?.base_url ?? '');
      setModel(saved.presets.find((p) => p.id === provider)?.id === 'anthropic' ? 'claude-opus-5-5' : '');
    } else {
      setBaseUrl(saved.base_url);
      setModel(saved.model);
    }
    setModels([]);
  }, [provider]); // eslint-disable-line react-hooks/exhaustive-deps

  const save = useMutation({
    mutationFn: () =>
      api.save({
        provider,
        model,
        base_url: provider === 'anthropic' ? '' : baseUrl,
        api_key: key.trim() ? key.trim() : sameProvider || !(saved.presets.find((p) => p.id === provider)?.needs_key ?? true) ? null : '',
        ai_invoice_reading: reading,
      }),
    onSuccess: (s) => {
      setKey('');
      toast.success(personal ? 'Your AI key is saved' : 'AI settings saved', `${s.active ?? 'AI'} is now used${personal ? ' for your questions' : ''}.`);
      onSaved(s);
    },
    onError: (e) => setProblem(errorMessage(e)),
  });
  const load = useMutation({
    mutationFn: () => api.models({ provider, base_url: baseUrl, api_key: key.trim() || null }),
    onSuccess: (list) => {
      setModels(list);
      setProblem(list.length ? null : 'The provider returned no models.');
    },
    onError: (e) => setProblem(errorMessage(e)),
  });
  const test = useMutation({ mutationFn: api.test });
  const remove = useMutation({
    mutationFn: api.remove,
    onSuccess: (s) => {
      setConfirmRemove(false);
      toast.success(personal ? 'Your AI key was removed' : 'AI provider removed', personal ? 'Your questions use the shop’s AI again.' : 'The AI assistant is switched off.');
      onSaved(s);
    },
  });

  const help = HELP[provider] ?? HELP.custom!;
  const needsKey = preset?.needs_key ?? true;
  const keyPlaceholder = sameProvider && saved.has_key ? `Saved key ${saved.key_hint ?? ''}. Leave empty to keep it` : 'Paste the API key';

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    setProblem(null);
    save.mutate();
  };

  return (
    <div className="grid min-w-0 gap-6 lg:grid-cols-[minmax(0,1fr)_20rem]">
      <Card title={personal ? 'Your own AI key' : 'AI provider'} description={personal ? 'Used only for your own questions and the invoices you upload, instead of the shop’s AI. Stored encrypted on the server; never shown again.' : 'The key is stored encrypted on the server and is never shown again, not even to administrators.'}>
        <form onSubmit={onSubmit} className="space-y-4">
          {saved.key_unreadable && <Alert tone="warning">The saved key can no longer be read (the server’s secret changed). Paste the key again.</Alert>}
          {problem && <Alert tone="error">{problem}</Alert>}
          <Select
            label="Provider"
            value={provider}
            onChange={(e) => setProvider(e.target.value)}
            options={saved.presets.map((p) => ({ value: p.id, label: p.label }))}
          />
          <p className="-mt-2 text-xs text-gray-500">
            {help.note}{' '}
            {help.url && <a href={help.url} target="_blank" rel="noopener noreferrer" className="font-medium text-brand-700 underline">Get a key</a>}
          </p>
          {provider !== 'anthropic' && (
            <Input
              label="Service address (API base URL)"
              value={baseUrl}
              onChange={(e) => setBaseUrl(e.target.value)}
              placeholder="https://…/v1"
              required={provider === 'custom'}
              hint="Filled in for known providers. Must start with https:// (http:// only for a model on this computer)."
            />
          )}
          {needsKey || provider === 'custom' ? (
            <Input
              label="API key"
              type="password"
              autoComplete="off"
              value={key}
              onChange={(e) => setKey(e.target.value)}
              placeholder={keyPlaceholder}
            />
          ) : null}
          <div className="flex items-end gap-2">
            <div className="min-w-0 flex-1">
              <Input
                label="Model"
                value={model}
                onChange={(e) => setModel(e.target.value)}
                list="ai-models"
                required
                placeholder="Press “Load models” or type the model name"
                hint="For reading invoices, choose a model that can read pictures (vision)."
              />
              <datalist id="ai-models">{models.map((m) => <option key={m} value={m} />)}</datalist>
            </div>
            <Button type="button" variant="secondary" icon={<ListRestart className="h-4 w-4" />} loading={load.isPending} onClick={() => { setProblem(null); load.mutate(); }} className="mb-[22px] shrink-0">
              Load models
            </Button>
          </div>
          {models.length > 0 && (
            <div className="flex max-h-40 flex-wrap gap-1.5 overflow-y-auto rounded-lg bg-gray-50 p-2" aria-label="Available models">
              {models.map((m) => (
                <button key={m} type="button" onClick={() => setModel(m)} className={`rounded-full border px-2.5 py-1 text-xs ${m === model ? 'border-brand-500 bg-brand-50 text-brand-800' : 'border-gray-200 bg-white text-gray-700 hover:border-brand-300'}`}>
                  {m}
                </button>
              ))}
            </div>
          )}
          <Checkbox
            label="Also read scanned invoices with this AI"
            description="Off: invoices are read with the built-in OCR (Tesseract). If the AI cannot answer, the OCR is used anyway."
            checked={reading}
            onChange={(e) => setReading(e.target.checked)}
          />
          <div className="flex flex-wrap gap-2 pt-2">
            <Button type="submit" icon={<Save className="h-4 w-4" />} loading={save.isPending} disabled={!model.trim()}>Save</Button>
            {saved.provider && (
              <Button type="button" variant="ghost" icon={<Trash2 className="h-4 w-4" />} onClick={() => setConfirmRemove(true)}>{personal ? 'Remove my key' : 'Remove AI provider'}</Button>
            )}
          </div>
        </form>
      </Card>

      <div className="space-y-6">
        <Card title="Status">
          <dl className="space-y-2 text-sm">
            <div className="flex justify-between gap-2"><dt className="text-gray-500">AI features</dt><dd>{saved.active ? <Badge tone="green">On</Badge> : <Badge tone="gray">Off</Badge>}</dd></div>
            <div className="flex justify-between gap-2"><dt className="text-gray-500">Provider</dt><dd className="text-right">{saved.active ?? '—'}</dd></div>
            {saved.model && <div className="flex justify-between gap-2"><dt className="text-gray-500">Model</dt><dd className="break-all text-right">{saved.model}</dd></div>}
            {saved.has_key && <div className="flex justify-between gap-2"><dt className="text-gray-500">Key</dt><dd className="flex items-center gap-1"><KeyRound className="h-3.5 w-3.5" aria-hidden />{saved.key_hint ?? 'saved'}</dd></div>}
            {saved.updated_at && <div className="flex justify-between gap-2"><dt className="text-gray-500">Changed</dt><dd>{formatDateTime(saved.updated_at)}</dd></div>}
          </dl>
          {personal ? (
            <p className="mt-3 text-xs text-gray-500">{saved.env_provider ? `Without your own key you use the shop’s AI (${saved.env_provider}).` : 'The shop has no AI set up; your own key switches the assistant on for you.'}</p>
          ) : !saved.provider && saved.env_provider && (
            <p className="mt-3 text-xs text-gray-500">Currently set in the server’s .env file ({saved.env_provider}). Saving here takes over from it.</p>
          )}
          <Button type="button" variant="secondary" className="mt-4 w-full" icon={<PlugZap className="h-4 w-4" />} loading={test.isPending} disabled={!saved.active} onClick={() => test.mutate()}>
            Test connection
          </Button>
          {test.data && (
            <p className={`mt-3 flex items-start gap-1.5 text-sm ${test.data.ok ? 'text-brand-700' : 'text-red-700'}`} role="status">
              {test.data.ok ? <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" /> : <XCircle className="mt-0.5 h-4 w-4 shrink-0" />}
              {test.data.ok ? `Working. ${test.data.model} answered: “${test.data.reply}”` : test.data.error}
            </p>
          )}
          {test.error && <p className="mt-3 text-sm text-red-700">{errorMessage(test.error)}</p>}
        </Card>
        <Card title="Good to know">
          <ul className="list-disc space-y-1.5 pl-4 text-xs text-gray-600">
            <li>Questions, attached receipts and the figures needed for an answer are sent to the chosen provider. The shop’s records stay on this server.</li>
            <li>Each question uses a little of the provider’s credit or free allowance.</li>
            <li>The assistant only sees what each person’s role allows, and nothing is saved until a person presses Confirm.</li>
          </ul>
        </Card>
      </div>

      <ConfirmDialog
        open={confirmRemove}
        title={personal ? 'Remove your AI key?' : 'Remove the AI provider?'}
        message={personal ? 'Your saved key is deleted. Your questions use the shop’s AI again (if it has one).' : 'The saved key is deleted and the AI assistant is switched off. Invoices are read with the built-in OCR. Conversations already held are kept.'}
        confirmLabel="Remove"
        loading={remove.isPending}
        onConfirm={() => remove.mutate()}
        onCancel={() => setConfirmRemove(false)}
      />
    </div>
  );
}
