/** Render unknown contract values (strings or {title|text|label|name}) as text. */
export function txt(x: unknown): string {
  if (x == null) return ''
  if (typeof x === 'string' || typeof x === 'number') return String(x)
  if (typeof x === 'object') {
    const o = x as Record<string, unknown>
    for (const k of ['title', 'text', 'label', 'name', 'summary', 'note']) if (typeof o[k] === 'string') return o[k] as string
    return Object.entries(o).map(([k, v]) => `${k.replace(/_/g, ' ')}: ${txt(v)}`).join(' · ')
  }
  return String(x)
}
export const when = (iso: string) => { const d = new Date(iso); return isNaN(+d) ? iso : d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' }) }

/** A readable reason from an `error` string like "PROVIDER_QUOTA_DAILY: The AI provider's daily limit…" (empty if there is none worth showing). */
export function limitNote(error?: string | null): string {
  if (!error || !error.startsWith('PROVIDER_QUOTA_DAILY')) return ''
  return error.split(': ').slice(1).join(': ') || 'The AI provider’s daily limit has been reached. Your work is saved; try again later.'
}
