import { Search } from 'lucide-react';
import { useId, useState } from 'react';

import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Field';
import { errorMessage } from '@/lib/errors';

/** The model name, with "Find models" to list what the service offers (e.g. the models
 * pulled in Ollama or loaded in LM Studio) and pick one. */
export function ModelField({ value, onChange, error, hint, find }: {
  value: string;
  onChange: (v: string) => void;
  error?: string;
  hint?: string;
  find: () => Promise<string[]>;
}) {
  const listId = useId();
  const [models, setModels] = useState<string[] | null>(null);
  const [looking, setLooking] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  const look = async () => {
    setLooking(true);
    setProblem(null);
    try {
      const found = await find();
      setModels(found);
      if (found.length === 0) setProblem('The service did not list any models. For Ollama, pull one first (for example “ollama pull llama3.2”).');
    } catch (e) {
      setModels(null);
      setProblem(errorMessage(e));
    } finally {
      setLooking(false);
    }
  };

  return (
    <div>
      <div className="flex items-end gap-2">
        <div className="min-w-0 flex-1">
          <Input label="Model" required value={value} onChange={(e) => onChange(e.target.value)} error={error} list={listId} autoComplete="off" />
        </div>
        <Button type="button" variant="secondary" icon={<Search className="h-4 w-4" />} loading={looking} onClick={look} className={error ? 'mb-6' : undefined}>Find models</Button>
      </div>
      <datalist id={listId}>{models?.map((m) => <option key={m} value={m} />)}</datalist>
      {hint && !error && <p className="mt-1 text-xs text-gray-500">{hint}</p>}
      {problem && <p className="mt-1 text-xs text-red-700" role="alert">{problem}</p>}
      {models && models.length > 0 && (
        <div className="mt-2">
          <p className="text-xs text-gray-600">{models.length} {models.length === 1 ? 'model' : 'models'} available. Choose one:</p>
          <ul className="mt-1 flex max-h-32 flex-wrap gap-1.5 overflow-y-auto">
            {models.map((m) => (
              <li key={m}>
                <button type="button" onClick={() => onChange(m)}
                  className={`rounded-full border px-2.5 py-1 font-mono text-xs ${m === value ? 'border-brand-600 bg-brand-50 text-brand-800' : 'border-gray-300 text-gray-700 hover:border-brand-400'}`}>
                  {m}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

/** Advice for services that run on the shop's own computers. */
export function LocalModelHelp({ provider }: { provider: string }) {
  if (provider !== 'ollama' && provider !== 'lmstudio' && provider !== 'custom') return null;
  return (
    <div className="rounded-lg border border-gray-200 bg-gray-50 p-3 text-xs text-gray-700 md:col-span-2">
      <p className="font-medium text-gray-900">Using a model on your own computer</p>
      <ul className="mt-1 list-disc space-y-1 pl-5">
        {provider === 'ollama' && <li>Install Ollama, then pull a model, e.g. <code>ollama pull llama3.2</code> (for reading invoices, a vision model such as <code>qwen2.5vl</code>). Leave the address empty to use <code>http://localhost:11434/v1</code>.</li>}
        {provider === 'lmstudio' && <li>In LM Studio, load a model and start the local server (Developer tab). Leave the address empty to use <code>http://localhost:1234/v1</code>.</li>}
        <li>“localhost” is the computer the app’s server runs on. If the app runs in Docker, use <code>http://host.docker.internal:11434/v1</code> (Ollama) or <code>http://host.docker.internal:1234/v1</code> (LM Studio).</li>
        <li>On another computer on your network, use its address, e.g. <code>http://192.168.1.20:11434/v1</code>, and let Ollama listen there with <code>OLLAMA_HOST=0.0.0.0</code>.</li>
        <li>No API key is needed. Nothing leaves your network, and there is nothing to pay per question.</li>
      </ul>
    </div>
  );
}
