/**
 * Real HTTP client for the Hawen / Haven FastAPI backend.
 * Sends cookie credentials and the required CSRF header on every state-changing call.
 */
export async function api(path, { method = 'GET', body } = {}) {
  const headers = { 'X-Requested-With': 'hawen' };
  const requestOptions = { method, credentials: 'same-origin', headers };
  if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
    requestOptions.body = JSON.stringify(body);
  }
  const response = await fetch(path, requestOptions);
  if (response.status === 204) return null;
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const error = new Error(data?.error?.message || `Request failed (${response.status})`);
    error.code = data?.error?.code || 'HTTP_ERROR';
    error.status = response.status;
    throw error;
  }
  return data;
}

export function uid() {
  return (globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random().toString(16).slice(2)}`).replace(/-/g, '').slice(0, 32);
}

export function formatDate(value) {
  if (!value) return '';
  const parsedDate = new Date(value);
  if (!Number.isFinite(parsedDate.getTime())) return String(value);
  return new Intl.DateTimeFormat('en', { dateStyle: 'medium', timeStyle: 'short' }).format(parsedDate);
}
