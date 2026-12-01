import { api } from './client';
import type { Page, UserBrief } from './types';

export interface ToolCall {
  tool: string;
  input: unknown;
  ok: boolean;
  summary: string;
}

export interface AssistantMessage {
  id: number;
  role: 'user' | 'assistant';
  content: string;
  attachment_name: string | null;
  attachment_mime: string | null;
  has_attachment: boolean;
  tool_log: ToolCall[] | null;
  model: string | null;
  input_tokens: number | null;
  output_tokens: number | null;
  error: string | null;
  created_at: string;
}

export interface Proposal {
  id: number;
  message_id: number | null;
  kind: 'EXPENSE' | 'INVOICE';
  payload: Record<string, string | number | boolean | null>;
  status: 'PENDING' | 'CONFIRMED' | 'CANCELLED';
  result_id: number | null;
  decided_at: string | null;
  created_at: string;
}

export interface Conversation {
  id: number;
  title: string;
  user: UserBrief;
  created_at: string;
  updated_at: string;
  messages: AssistantMessage[];
  proposals: Proposal[];
}

export interface ConversationSummary {
  id: number;
  title: string;
  user: UserBrief;
  created_at: string;
  updated_at: string;
  messages: number;
}

export interface AssistantStatus {
  enabled: boolean;
  model: string | null;
  provider: string | null;
  /** True when the answer uses this person's own AI key. */
  personal?: boolean;
  ai_invoice_reading: boolean;
  tools: string[];
  can_see_all: boolean;
}

export interface ProviderPreset {
  id: string;
  label: string;
  base_url: string;
  needs_key: boolean;
}

export interface AISettings {
  provider: string | null;
  base_url: string;
  model: string;
  ai_invoice_reading: boolean;
  has_key: boolean;
  key_hint: string | null;
  key_unreadable: boolean;
  updated_at: string | null;
  env_provider: string | null;
  active: string | null;
  presets: ProviderPreset[];
}

export interface AISettingsInput {
  provider: string;
  model: string;
  base_url: string;
  /** null keeps the saved key; '' removes it. */
  api_key: string | null;
  ai_invoice_reading: boolean;
}

export const aiSettingsApi = {
  get: () => api.get<AISettings>('/assistant/settings').then((r) => r.data),
  save: (body: AISettingsInput) => api.put<AISettings>('/assistant/settings', body).then((r) => r.data),
  remove: () => api.delete<AISettings>('/assistant/settings').then((r) => r.data),
  models: (body: { provider: string; base_url: string; api_key: string | null }) =>
    api.post<string[]>('/assistant/settings/models', body, { timeout: 60_000 }).then((r) => r.data),
  test: () =>
    api
      .post<{ ok: boolean; provider: string | null; model: string | null; reply: string | null; error: string | null }>(
        '/assistant/settings/test', null, { timeout: 120_000 },
      )
      .then((r) => r.data),
};

/** A person's own AI key, used for their questions instead of the shop's provider. */
export const myAiSettingsApi = {
  get: () => api.get<AISettings>('/assistant/my-settings').then((r) => r.data),
  save: (body: AISettingsInput) => api.put<AISettings>('/assistant/my-settings', body).then((r) => r.data),
  remove: () => api.delete<AISettings>('/assistant/my-settings').then((r) => r.data),
  models: (body: { provider: string; base_url: string; api_key: string | null }) =>
    api.post<string[]>('/assistant/my-settings/models', body, { timeout: 60_000 }).then((r) => r.data),
  test: () =>
    api
      .post<{ ok: boolean; provider: string | null; model: string | null; reply: string | null; error: string | null }>(
        '/assistant/my-settings/test', null, { timeout: 120_000 },
      )
      .then((r) => r.data),
};

export type SettingsApi = typeof aiSettingsApi;

export const assistantApi = {
  status: () => api.get<AssistantStatus>('/assistant/status').then((r) => r.data),
  conversations: (q: { page?: number; everyone?: boolean }) =>
    api
      .get<Page<ConversationSummary>>('/assistant/conversations', { params: { page_size: 30, ...q } })
      .then((r) => r.data),
  conversation: (id: number) =>
    api.get<Conversation>(`/assistant/conversations/${id}`).then((r) => r.data),
  /** The AI may look up several records before answering: allow it time. */
  ask: (body: { text: string; conversationId?: number | null; file?: File | null }) => {
    const form = new FormData();
    form.append('text', body.text);
    if (body.conversationId) form.append('conversation_id', String(body.conversationId));
    if (body.file) form.append('file', body.file);
    return api.post<Conversation>('/assistant/messages', form, { timeout: 300_000 }).then((r) => r.data);
  },
  attachment: (messageId: number) =>
    api
      .get<Blob>(`/assistant/messages/${messageId}/attachment`, { responseType: 'blob' })
      .then((r) => r.data),
  confirm: (id: number) => api.post<Proposal>(`/assistant/proposals/${id}/confirm`).then((r) => r.data),
  cancel: (id: number) => api.post<Proposal>(`/assistant/proposals/${id}/cancel`).then((r) => r.data),
};
