import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError } from './api'

export function useLoad<T>(fn: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<ApiError | null>(null)
  const [loading, setLoading] = useState(true)
  const fnRef = useRef(fn); fnRef.current = fn
  const reload = useCallback(() => {
    setLoading(true)
    return fnRef.current().then(d => { setData(d); setError(null); return d })
      .catch(e => { setError(e as ApiError); return null })
      .finally(() => setLoading(false))
  }, [])
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { reload() }, deps)
  return { data, setData, error, loading, reload }
}

/** Calls fn every `ms` while `active` is true. Errors are swallowed (next tick retries). */
export function usePoll(fn: () => Promise<unknown>, ms: number, active: boolean) {
  const fnRef = useRef(fn); fnRef.current = fn
  useEffect(() => {
    if (!active) return
    let stop = false
    let t: ReturnType<typeof setTimeout>
    const tick = async () => {
      try { await fnRef.current() } catch { /* retry */ }
      if (!stop) t = setTimeout(tick, ms)
    }
    t = setTimeout(tick, ms)
    return () => { stop = true; clearTimeout(t) }
  }, [ms, active])
}

export function useMedia(q: string) {
  const get = () => typeof window !== 'undefined' && window.matchMedia(q).matches
  const [m, setM] = useState(get)
  useEffect(() => {
    const mq = window.matchMedia(q)
    const f = () => setM(mq.matches)
    mq.addEventListener('change', f); f()
    return () => mq.removeEventListener('change', f)
  }, [q])
  return m
}
