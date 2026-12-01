import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { aiSettingsApi, type AISettings } from '@/api/assistant';
import { renderWithProviders } from '@/test/utils';

import { AISettingsPage } from './AISettingsPage';

// No real session check during these tests (the page itself needs no user data).
vi.mock('@/api/client', async (original) => ({
  ...(await original<typeof import('@/api/client')>()),
  refreshAccessToken: vi.fn().mockRejectedValue(new Error('no session')),
}));
vi.mock('@/api/assistant', () => ({
  aiSettingsApi: { get: vi.fn(), save: vi.fn(), remove: vi.fn(), test: vi.fn() },
}));

const providers = [
  { id: 'anthropic', label: 'Anthropic (Claude)', base_url: '', key_url: 'https://console.anthropic.com/settings/keys', needs_key: true, model_hint: 'claude-opus-5-5' },
  { id: 'openai', label: 'OpenAI', base_url: 'https://api.openai.com/v1', key_url: 'https://platform.openai.com/api-keys', needs_key: true, model_hint: 'the model name' },
  { id: 'custom', label: 'Any other OpenAI-compatible service', base_url: '', key_url: '', needs_key: false, model_hint: '' },
];

const off: AISettings = {
  source: null, provider: null, provider_label: null, model: null, base_url: null, effort: 'medium',
  invoice_reading: true, key_saved: false, key_hint: null, key_unreadable: false,
      allow_personal_keys: true,
      allow_personal_addresses: false, providers,
};

describe('AISettingsPage', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.mocked(aiSettingsApi.get).mockResolvedValue(off);
  });

  it('lets an administrator pick any service, checks the form, and saves the key', async () => {
    vi.mocked(aiSettingsApi.save).mockResolvedValue({ ...off, source: 'settings page', provider: 'openai', provider_label: 'OpenAI', model: 'my-model', key_saved: true, key_hint: '…WXYZ' });
    renderWithProviders(<AISettingsPage />);
    expect(await screen.findByText(/The AI features are off/)).toBeInTheDocument();

    await userEvent.selectOptions(screen.getByLabelText('Service'), 'openai');
    expect(screen.getByRole('link', { name: /Get an API key from OpenAI/ })).toHaveAttribute('href', 'https://platform.openai.com/api-keys');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByText('Enter the model name the service expects.')).toBeInTheDocument();
    expect(screen.getByText('Enter the API key from OpenAI.')).toBeInTheDocument();
    expect(aiSettingsApi.save).not.toHaveBeenCalled();

    await userEvent.type(screen.getByLabelText(/^Model/), 'my-model');
    await userEvent.type(screen.getByLabelText(/^API key/), 'sk-test-WXYZ');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(aiSettingsApi.save).toHaveBeenCalled());
    expect(vi.mocked(aiSettingsApi.save).mock.calls[0]?.[0]).toMatchObject({ provider: 'openai', model: 'my-model', api_key: 'sk-test-WXYZ' });
    expect(await screen.findByText('AI settings saved')).toBeInTheDocument();
    expect(await screen.findByText(/In use:/)).toBeInTheDocument();
  });

  it('tests the connection and shows the answer', async () => {
    vi.mocked(aiSettingsApi.test).mockResolvedValue({ ok: false, message: 'OpenAI refused the API key. Check it under AI settings.', model: null, milliseconds: 120 });
    renderWithProviders(<AISettingsPage />);
    await userEvent.selectOptions(await screen.findByLabelText('Service'), 'openai');
    await userEvent.type(screen.getByLabelText(/^Model/), 'm');
    await userEvent.type(screen.getByLabelText(/^API key/), 'bad');
    await userEvent.click(screen.getByRole('button', { name: 'Test connection' }));
    expect(await screen.findByText('OpenAI refused the API key. Check it under AI settings.')).toBeInTheDocument();
  });

  it('asks for the address of any other OpenAI-compatible service', async () => {
    renderWithProviders(<AISettingsPage />);
    await userEvent.selectOptions(await screen.findByLabelText('Service'), 'custom');
    await userEvent.type(screen.getByLabelText(/^Model/), 'local-model');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByText(/Enter the service’s address/)).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText(/^Service address/), 'ftp://x');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByText(/must start with https:\/\//)).toBeInTheDocument();
    expect(aiSettingsApi.save).not.toHaveBeenCalled();
  });
});
