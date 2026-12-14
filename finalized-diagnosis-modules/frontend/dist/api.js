/**
 * Real HTTP client for the Hawen / Haven FastAPI backend.
 * Sends cookie credentials and the required CSRF header on every state-changing call.
 */
export async function api(path, { method = 'GET', body } = {}) {
  const headers = { 'X-Requested-With': 'hawen' };
  const opts = { method, credentials: 'same-origin', headers };
  if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(path, opts);
  if (res.status === 204) return null;
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    const err = new Error(data?.error?.message || `Request failed (${res.status})`);
    err.code = data?.error?.code || 'HTTP_ERROR';
    err.status = res.status;
    throw err;
  }
  return data;
}

export function uid() {
  return (globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random().toString(16).slice(2)}`).replace(/-/g, '').slice(0, 32);
}

export function formatDate(value) {
  if (!value) return '';
  const d = new Date(value);
  if (!Number.isFinite(d.getTime())) return String(value);
  return new Intl.DateTimeFormat('en', { dateStyle: 'medium', timeStyle: 'short' }).format(d);
}
