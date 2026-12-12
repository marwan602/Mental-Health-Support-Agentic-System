import { createContext, useCallback, useContext, useEffect, useState, ReactNode } from 'react'
import { api, setUnauthorizedHandler, User } from './api'
import { applyTheme } from './theme'

interface AuthCtx { user: User | null; ready: boolean; setUser: (u: User | null) => void; logout: () => Promise<void> }
const Ctx = createContext<AuthCtx>({ user: null, ready: false, setUser: () => {}, logout: async () => {} })
export const useAuth = () => useContext(Ctx)
export const homeFor = (u: User) => (u.role === 'clinician' ? '/review' : '/home')

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [ready, setReady] = useState(false)
  useEffect(() => {
    setUnauthorizedHandler(() => setUser(null))
    api.me().then(r => setUser(r.user)).catch(() => setUser(null)).finally(() => setReady(true))
    return () => setUnauthorizedHandler(null)
  }, [])
  // Apply the saved appearance whenever a patient is signed in (login, reload); reset on sign-out.
  useEffect(() => {
    if (user?.role === 'patient') api.profile().then(p => applyTheme(p.prefs?.appearance)).catch(() => {})
    else applyTheme('light')
  }, [user?.id, user?.role])
  const logout = useCallback(async () => { try { await api.logout() } catch { /* ignore */ } setUser(null) }, [])
  return <Ctx.Provider value={{ user, ready, setUser, logout }}>{children}</Ctx.Provider>
}
