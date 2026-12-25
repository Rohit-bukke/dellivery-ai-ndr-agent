/**
 * Thin API client communicating strictly with backend REST endpoints.
 * Stores only the short-lived bearer token in sessionStorage (never API keys or PII).
 */

const API_BASE = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '');
const TOKEN_KEY = 'dellivery_ops_token';

export function getToken() {
  return window.sessionStorage.getItem(TOKEN_KEY);
}

export function setToken(token) {
  if (token) {
    window.sessionStorage.setItem(TOKEN_KEY, token);
  } else {
    window.sessionStorage.removeItem(TOKEN_KEY);
  }
}

async function request(path, { method = 'GET', body, token } = {}) {
  const headers = { 'Content-Type': 'application/json' };
  const activeToken = token ?? getToken();
  if (activeToken) {
    headers.Authorization = `Bearer ${activeToken}`;
  }
  const resp = await fetch(`${API_BASE}${path}`, {
    method,
    headers,
    body: body ? JSON.stringify(body) : undefined,
  });
  let payload = null;
  try {
    payload = await resp.json();
  } catch {
    payload = null;
  }
  if (!resp.ok) {
    const errMsg =
      payload?.error?.message ||
      payload?.detail?.message ||
      `Request failed (${resp.status})`;
    const err = new Error(errMsg);
    err.status = resp.status;
    err.code = payload?.error?.code || payload?.detail?.code;
    throw err;
  }
  return payload;
}

export const api = {
  login: (email, password) =>
    request('/api/v1/auth/login', { method: 'POST', body: { email, password }, token: '' }),
  me: () => request('/api/v1/auth/me'),
  metrics: () => request('/api/v1/metrics/overview'),
  brands: () => request('/api/v1/brands'),
  queue: (params = {}) => {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== '' && v !== null && v !== undefined) qs.set(k, String(v));
    });
    return request(`/api/v1/queue?${qs.toString()}`);
  },
  syncNdrs: (maxPages = 1) =>
    request('/api/v1/ndr-events/sync', { method: 'POST', body: { page_size: 50, max_pages: maxPages } }),
  shipmentDetail: (awb, revealPii = false) =>
    request(`/api/v1/shipments/${encodeURIComponent(awb)}/detail${revealPii ? '?reveal_pii=true' : ''}`),
  startConversation: (ndrId) =>
    request('/api/v1/conversations/start', { method: 'POST', body: { ndr_id: ndrId } }),
  takeover: (conversationId) =>
    request(`/api/v1/conversations/${conversationId}/takeover`, { method: 'POST', body: {} }),
  release: (conversationId) =>
    request(`/api/v1/conversations/${conversationId}/release`, { method: 'POST', body: {} }),
  humanReply: (conversationId, text) =>
    request(`/api/v1/conversations/${conversationId}/human-reply`, { method: 'POST', body: { text } }),
  sendReminder: (conversationId) =>
    request(`/api/v1/conversations/${conversationId}/reminder`, { method: 'POST' }),
  reconcileAction: (actionId) =>
    request(`/api/v1/actions/${actionId}/reconcile`, { method: 'POST' }),
  chatList: () => request('/api/v1/chat', { token: '' }),
  chatSession: (awb) => request(`/api/v1/chat/${encodeURIComponent(awb)}`, { token: '' }),
  chatSend: (awb, text) =>
    request(`/api/v1/chat/${encodeURIComponent(awb)}/messages`, {
      method: 'POST',
      body: { text },
      token: '',
    }),
  evalHarnessReport: () => request('/api/v1/eval-harness/report'),
  evalHarnessRun: () => request('/api/v1/eval-harness/run', { method: 'POST' }),
};
