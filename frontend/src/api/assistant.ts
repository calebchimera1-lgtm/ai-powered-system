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
  ai_invoice_reading: boolean;
  tools: string[];
  can_see_all: boolean;
  /** Answering with the user's own AI service (My account → My AI service). */
  own_settings?: boolean;
}

export const assistantApi = {
  status: () => api.get<AssistantStatus>('/assistant/status').then((r) => r.data),
  conversations: (q: { page?: number; everyone?: boolean }) =>
    api
      .get<Page<ConversationSummary>>('/assistant/conversations', { params: { page_size: 30, ...q } })
      .then((r) => r.data),
  conversation: (id: number) =>
    api.get<Conversation>(`/assistant/conversations/${id}`).then((r) => r.data),
  /** Claude may look up several records before answering: allow it time. */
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

// --- AI settings (Super Administrator) --------------------------------------------------

export interface AIProviderOption {
  id: string;
  label: string;
  base_url: string;
  key_url: string;
  needs_key: boolean;
  model_hint: string;
}

export interface AISettings {
  source: 'settings page' | '.env' | null;
  provider: string | null;
  provider_label: string | null;
  model: string | null;
  base_url: string | null;
  effort: string;
  invoice_reading: boolean;
  key_saved: boolean;
  key_hint: string | null;
  key_unreadable: boolean;
  allow_personal_keys: boolean;
  allow_personal_addresses: boolean;
  providers: AIProviderOption[];
}

export interface AISettingsInput {
  provider: string;
  model: string;
  base_url?: string | null;
  api_key?: string | null;
  clear_key?: boolean;
  effort: string;
  invoice_reading: boolean;
  allow_personal_keys?: boolean;
  allow_personal_addresses?: boolean;
}

export interface AITestResult {
  ok: boolean;
  message: string;
  model: string | null;
  milliseconds: number | null;
}

export const aiSettingsApi = {
  get: () => api.get<AISettings>('/system/ai').then((r) => r.data),
  save: (body: AISettingsInput) => api.put<AISettings>('/system/ai', body).then((r) => r.data),
  remove: () => api.delete<AISettings>('/system/ai').then((r) => r.data),
  test: (body: AISettingsInput) => api.post<AITestResult>('/system/ai/test', body, { timeout: 200_000 }).then((r) => r.data),
  /** The models the service offers, e.g. those pulled in Ollama. */
  models: (body: AISettingsInput) => api.post<{ models: string[] }>('/system/ai/models', body).then((r) => r.data.models),
};

// --- My AI service (any member of staff, if the administrator allows it) ----------------

export interface MyAISettings {
  allowed: boolean;
  addresses_allowed: boolean;
  saved: boolean;
  enabled: boolean;
  in_use: boolean;
  provider: string | null;
  provider_label: string | null;
  model: string | null;
  base_url: string | null;
  key_saved: boolean;
  key_hint: string | null;
  key_unreadable: boolean;
  shop: { provider_label: string; model: string } | null;
  providers: AIProviderOption[];
}

export interface MyAIInput {
  provider: string;
  model: string;
  base_url?: string | null;
  api_key?: string | null;
  clear_key?: boolean;
  enabled: boolean;
}

export const myAiApi = {
  get: () => api.get<MyAISettings>('/me/ai').then((r) => r.data),
  save: (body: MyAIInput) => api.put<MyAISettings>('/me/ai', body).then((r) => r.data),
  remove: () => api.delete<MyAISettings>('/me/ai').then((r) => r.data),
  test: (body: MyAIInput) => api.post<AITestResult>('/me/ai/test', body, { timeout: 200_000 }).then((r) => r.data),
  models: (body: MyAIInput) => api.post<{ models: string[] }>('/me/ai/models', body).then((r) => r.data.models),
};
