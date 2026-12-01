import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { aiSettingsApi, type AISettings } from '@/api/assistant';
import * as client from '@/api/client';
import { makeUser, renderWithProviders } from '@/test/utils';

import { AISettingsPage } from './AISettingsPage';

vi.mock('@/api/assistant', () => ({
  aiSettingsApi: { get: vi.fn(), save: vi.fn(), remove: vi.fn(), models: vi.fn(), test: vi.fn() },
}));

const presets = [
  { id: 'anthropic', label: 'Anthropic Claude', base_url: '', needs_key: true },
  { id: 'openai', label: 'OpenAI (ChatGPT)', base_url: 'https://api.openai.com/v1', needs_key: true },
  { id: 'gemini', label: 'Google Gemini', base_url: 'https://generativelanguage.googleapis.com/v1beta/openai', needs_key: true },
  { id: 'ollama', label: 'Ollama (model on this computer, no key)', base_url: 'http://host.docker.internal:11434/v1', needs_key: false },
];
const empty: AISettings = {
  provider: null, base_url: '', model: '', ai_invoice_reading: true, has_key: false, key_hint: null,
  key_unreadable: false, updated_at: null, env_provider: null, active: null, presets,
};

describe('AISettingsPage', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(client, 'refreshAccessToken').mockResolvedValue({ access_token: 't', token_type: 'bearer', expires_in: 900, user: makeUser('super_admin') });
  });

  it('saves a Gemini key with a model picked from the provider’s list', async () => {
    vi.mocked(aiSettingsApi.get).mockResolvedValue(empty);
    vi.mocked(aiSettingsApi.models).mockResolvedValue(['gemini-flash', 'gemini-pro']);
    vi.mocked(aiSettingsApi.save).mockResolvedValue({ ...empty, provider: 'gemini', model: 'gemini-pro', has_key: true, key_hint: '…abcd', active: 'Google Gemini', updated_at: '2026-12-01T10:00:00Z' });
    renderWithProviders(<AISettingsPage />);
    await userEvent.selectOptions(await screen.findByLabelText('Provider'), 'gemini');
    expect(screen.getByLabelText(/Service address/)).toHaveValue('https://generativelanguage.googleapis.com/v1beta/openai');
    expect(screen.getByRole('link', { name: 'Get a key' })).toHaveAttribute('href', 'https://aistudio.google.com/apikey');
    await userEvent.type(screen.getByLabelText('API key'), 'AIza-secret-abcd');
    await userEvent.click(screen.getByRole('button', { name: /Load models/ }));
    await userEvent.click(await screen.findByRole('button', { name: 'gemini-pro' }));
    expect(aiSettingsApi.models).toHaveBeenCalledWith({ provider: 'gemini', base_url: 'https://generativelanguage.googleapis.com/v1beta/openai', api_key: 'AIza-secret-abcd' });
    await userEvent.click(screen.getByRole('button', { name: /^Save$/ }));
    await waitFor(() => expect(aiSettingsApi.save).toHaveBeenCalled());
    expect(vi.mocked(aiSettingsApi.save).mock.calls[0]?.[0]).toEqual({
      provider: 'gemini', model: 'gemini-pro', base_url: 'https://generativelanguage.googleapis.com/v1beta/openai',
      api_key: 'AIza-secret-abcd', ai_invoice_reading: true,
    });
  });

  it('never shows a saved key, only its last characters, and keeps it when left empty', async () => {
    const saved = { ...empty, provider: 'openai', base_url: 'https://api.openai.com/v1', model: 'mini', has_key: true, key_hint: '…7890', active: 'OpenAI (ChatGPT)', updated_at: '2026-12-01T10:00:00Z' };
    vi.mocked(aiSettingsApi.get).mockResolvedValue(saved);
    vi.mocked(aiSettingsApi.save).mockResolvedValue(saved);
    vi.mocked(aiSettingsApi.test).mockResolvedValue({ ok: true, provider: 'OpenAI (ChatGPT)', model: 'mini', reply: 'ready', error: null });
    renderWithProviders(<AISettingsPage />);
    const key = await screen.findByLabelText('API key');
    expect(key).toHaveValue('');
    expect(key).toHaveAttribute('placeholder', expect.stringContaining('…7890'));
    await userEvent.click(screen.getByRole('button', { name: /^Save$/ }));
    await waitFor(() => expect(vi.mocked(aiSettingsApi.save).mock.calls[0]?.[0].api_key).toBeNull());
    await userEvent.click(screen.getByRole('button', { name: /Test connection/ }));
    expect(await screen.findByText(/mini answered: “ready”/)).toBeInTheDocument();
  });
});
