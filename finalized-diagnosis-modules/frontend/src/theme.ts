export type Appearance = 'light' | 'dark'
export function applyTheme(a: Appearance | undefined | null) {
  const el = document.documentElement
  if (a === 'dark') el.setAttribute('data-theme', 'dark')
  else el.removeAttribute('data-theme')
}

/** Opens the Crisis sheet from anywhere (the Shell listens). Pages call this when the API reports `safety`. */
export const CRISIS_EVENT = 'hawen:crisis'
let listeners = 0
let pending = false
export function openCrisis() { if (listeners > 0) window.dispatchEvent(new Event(CRISIS_EVENT)); else pending = true }
/** Shell calls this on mount: registers a listener and returns true if a request arrived while none was mounted. */
export function crisisListen(on: () => void): () => void {
  listeners++
  window.addEventListener(CRISIS_EVENT, on)
  if (pending) { pending = false; on() }
  return () => { listeners--; window.removeEventListener(CRISIS_EVENT, on) }
}
