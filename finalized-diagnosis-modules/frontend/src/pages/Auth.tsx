import { FormEvent, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, ApiError, User } from '../api'
import { homeFor, useAuth } from '../auth'
import { Shell } from '../components/Shell'
import { Icon } from '../components/ui'

function Password({ value, onChange, label = 'Password', placeholder, autoComplete }: { value: string; onChange: (v: string) => void; label?: string; placeholder?: string; autoComplete: string }) {
  const [show, setShow] = useState(false)
  return (
    <label className="f">{label}
      <span className="pwrap">
        <input className="in" type={show ? 'text' : 'password'} value={value} onChange={e => onChange(e.target.value)} placeholder={placeholder} autoComplete={autoComplete} required />
        <button type="button" onClick={() => setShow(s => !s)} aria-label={show ? 'Hide password' : 'Show password'}><Icon name="eye" /></button>
      </span>
    </label>
  )
}

function useDone() {
  const { setUser } = useAuth()
  const nav = useNavigate()
  return (u: User) => { setUser(u); nav(homeFor(u), { replace: true }) }
}

export function SignIn() {
  const done = useDone()
  const [email, setEmail] = useState(''); const [password, setPassword] = useState('')
  const [err, setErr] = useState(''); const [busy, setBusy] = useState(false)
  async function submit(e: FormEvent) {
    e.preventDefault(); setBusy(true); setErr('')
    try { done((await api.login({ email: email.trim(), password })).user) }
    catch (x) { const a = x as ApiError; setErr(a.code === 'BAD_CREDENTIALS' ? 'That email and password don’t match. Please check and try again.' : a.message) }
    finally { setBusy(false) }
  }
  return (
    <Shell variant="public" back="/welcome" tabs={false}>
      <h1>Welcome back.</h1>
      <p className="muted" style={{ marginTop: -6 }}>Sign in to your private space.</p>
      <form className="stack" onSubmit={submit} style={{ gap: 18, marginTop: 8 }}>
        <label className="f">Email address<input className="in" type="email" value={email} onChange={e => setEmail(e.target.value)} placeholder="you@example.com" autoComplete="email" required /></label>
        <Password value={password} onChange={setPassword} autoComplete="current-password" placeholder="Your password" />
        {err && <p className="err" role="alert">{err}</p>}
        <button className="btn primary" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
      </form>
      <p style={{ textAlign: 'center', color: 'var(--green-ink)' }}><Link to="/signup" style={{ display: 'inline-block', padding: '10px 0' }}>No account yet? Create one</Link></p>
    </Shell>
  )
}

export function SignUp() {
  const done = useDone()
  const [name, setName] = useState(''); const [email, setEmail] = useState('')
  const [password, setPassword] = useState(''); const [age, setAge] = useState('')
  const [terms, setTerms] = useState(false)
  const [err, setErr] = useState(''); const [busy, setBusy] = useState(false)
  const reqs = [
    { ok: password.length >= 8, t: 'At least 8 characters' },
    { ok: /\p{L}/u.test(password), t: 'A letter' },
    { ok: /\p{Nd}/u.test(password), t: 'A number' },
  ]
  const ageN = parseInt(age, 10)
  const valid = name.trim() && email.trim() && reqs.every(r => r.ok) && ageN > 0 && terms
  async function submit(e: FormEvent) {
    e.preventDefault()
    if (ageN < 18) { setErr('hawen is for adults aged 18 and over.'); return }
    setBusy(true); setErr('')
    try { done((await api.signup({ name: name.trim(), email: email.trim(), password, age: ageN })).user) }
    catch (x) {
      const a = x as ApiError
      setErr(a.code === 'AGE_NOT_ELIGIBLE' ? 'hawen is for adults aged 18 and over.' : a.code === 'WEAK_PASSWORD' ? 'Please choose a stronger password: 8 or more characters with a letter and a number.' : a.code === 'EMAIL_TAKEN' ? 'There’s already an account with that email. Try signing in instead.' : a.message)
    } finally { setBusy(false) }
  }
  return (
    <Shell variant="public" back="/welcome" tabs={false}>
      <h1>Start with a little care.</h1>
      <p className="muted" style={{ marginTop: -6 }}>Create your private wellbeing space.</p>
      <form className="stack" onSubmit={submit} style={{ gap: 16 }}>
        <label className="f">Full name<input className="in" value={name} onChange={e => setName(e.target.value)} placeholder="Your name" autoComplete="name" required /></label>
        <label className="f">Email address<input className="in" type="email" value={email} onChange={e => setEmail(e.target.value)} placeholder="you@example.com" autoComplete="email" required /></label>
        <Password value={password} onChange={setPassword} autoComplete="new-password" placeholder="Choose a strong password" />
        <div aria-live="polite">
          <p style={{ fontWeight: 600, fontSize: 14, marginBottom: 6 }}>Your password needs:</p>
          <ul className="req">{reqs.map(r => <li key={r.t} className={r.ok ? 'ok' : ''}><i />{r.t}</li>)}</ul>
        </div>
        <label className="f">Age<input className="in" type="number" inputMode="numeric" min={0} max={120} value={age} onChange={e => setAge(e.target.value)} placeholder="Your age (18 or over)" required /></label>
        <label className="check"><input type="checkbox" checked={terms} onChange={e => setTerms(e.target.checked)} /><span>I agree to the Terms of use and Privacy policy. I understand AI support does not replace professional care.</span></label>
        {err && <p className="err" role="alert">{err}</p>}
        <button className="btn primary" disabled={busy || !valid}>{busy ? 'Creating…' : 'Create account'}</button>
      </form>
      <p style={{ textAlign: 'center', color: 'var(--green-ink)' }}><Link to="/signin" style={{ display: 'inline-block', padding: '10px 0' }}>Already have an account? Sign in</Link></p>
    </Shell>
  )
}
