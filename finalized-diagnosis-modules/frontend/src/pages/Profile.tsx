import { useEffect, useRef, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { api, Prefs, ProfileView, TrustedContact } from '../api'
import { useAuth } from '../auth'
import { Card, friendlyError, Icon, PageError, PageLoading } from '../components/ui'
import { Shell } from '../components/Shell'
import { useLoad } from '../hooks'
import { applyTheme } from '../theme'

const PACE = { gentle: 'Gentle · a lighter touch', balanced: 'Balanced · Once a week', steady: 'Steady · Keep momentum' } as const
const hm = (t: string) => { const [h, m] = t.split(':').map(Number); if (isNaN(h)) return t; return `${((h + 11) % 12) + 1}:${String(m || 0).padStart(2, '0')} ${h < 12 ? 'AM' : 'PM'}` }

function Toggle({ on, label, onChange }: { on: boolean; label: string; onChange: (v: boolean) => void }) {
  return <span className="toggle-wrap"><button type="button" role="switch" className="toggle" aria-checked={on} aria-label={label} onClick={() => onChange(!on)} /></span>
}

export function PatientProfile() {
  const { user, logout, setUser } = useAuth()
  const nav = useNavigate()
  const loc = useLocation()
  const { data, setData, error, loading, reload } = useLoad<ProfileView>(() => api.profile(), [])
  const [saved, setSaved] = useState('')
  const [err, setErr] = useState('')
  const timer = useRef<ReturnType<typeof setTimeout>>()
  const [contact, setContact] = useState<TrustedContact>({ name: '', phone: '', note: '' })
  const [editContact, setEditContact] = useState(false)
  const [delOpen, setDelOpen] = useState(false)
  const [pw, setPw] = useState('')
  const [delErr, setDelErr] = useState('')
  const [delBusy, setDelBusy] = useState(false)
  const [exportMsg, setExportMsg] = useState('')

  useEffect(() => { if (data) setContact(data.trusted_contact ?? { name: '', phone: '', note: '' }) }, [data?.trusted_contact])
  useEffect(() => { if (data && loc.hash) document.getElementById(loc.hash.slice(1))?.scrollIntoView?.({ block: 'start' }) }, [!!data, loc.hash])
  const flash = (m = 'Saved ✓') => { setSaved(m); clearTimeout(timer.current); timer.current = setTimeout(() => setSaved(''), 2500) }

  type PrefPatch = Parameters<typeof api.patchProfile>[0]['prefs']
  async function patch(prefs: PrefPatch) {
    if (!data?.prefs) return
    const before = data
    const merged: Prefs = { ...data.prefs, ...prefs, notifications: { ...data.prefs.notifications, ...prefs?.notifications }, quiet_hours: { ...data.prefs.quiet_hours, ...prefs?.quiet_hours } } as Prefs
    setData({ ...data, prefs: merged }); setErr('')
    if (prefs?.appearance) applyTheme(prefs.appearance)
    try { const r = await api.patchProfile({ prefs }); setData(r); flash() }
    catch (e) { setData(before); applyTheme(before.prefs?.appearance); setErr(friendlyError(e)) }
  }
  async function saveContact(e: React.FormEvent) {
    e.preventDefault(); setErr('')
    if (!contact.name.trim()) { setErr('Add a name for your trusted person.'); return }
    try { const r = await api.saveContact({ name: contact.name.trim(), phone: contact.phone.trim(), note: contact.note.trim() }); setData(d => d && { ...d, trusted_contact: r.trusted_contact }); setEditContact(false); flash() }
    catch (e2) { setErr(friendlyError(e2)) }
  }
  async function removeContact() {
    try { await api.removeContact(); setData(d => d && { ...d, trusted_contact: null }); setContact({ name: '', phone: '', note: '' }); setEditContact(false); flash('Removed ✓') } catch (e) { setErr(friendlyError(e)) }
  }
  async function exportData() {
    setExportMsg('')
    try {
      const j = await api.exportData()
      const url = URL.createObjectURL(new Blob([JSON.stringify(j, null, 2)], { type: 'application/json' }))
      const a = document.createElement('a'); a.href = url; a.download = 'hawen-data.json'; document.body.appendChild(a); a.click(); a.remove()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
      setExportMsg('Your data was downloaded as hawen-data.json.')
    } catch (e) { setExportMsg(friendlyError(e)) }
  }
  async function deleteAll(e: React.FormEvent) {
    e.preventDefault(); setDelBusy(true); setDelErr('')
    try { await api.deleteAccount(pw); applyTheme('light'); setUser(null); nav('/welcome', { replace: true }) }
    catch (e2) { setDelErr(friendlyError(e2)); setDelBusy(false) }
  }

  const name = data?.user.name ?? user?.name ?? ''
  const initials = name.split(/\s+/).filter(Boolean).slice(0, 2).map(w => w[0]).join('').toUpperCase()
  const p = data?.prefs
  const tc = data?.trusted_contact

  return (
    <Shell>
      {loading && !data && <PageLoading />}
      {error && !data && <PageError error={error} reload={reload} />}
      {data && p && (
        <>
          <div className="stack" style={{ alignItems: 'center', gap: 8 }}>
            <div className="avatar" aria-hidden="true">{initials}</div>
            <h1 style={{ fontSize: 32 }}>{name}</h1>
            <p className="muted row" style={{ gap: 8 }}><Icon name="mail" />{data.user.email}</p>
          </div>
          <div role="status" aria-live="polite" className="saved" style={{ textAlign: 'center' }}>{saved}</div>
          {err && <p className="err" role="alert">{err}</p>}

          <h2>Preferences</h2>
          <Card className="stack" style={{ gap: 12 }}>
            <div role="group" aria-labelledby="pace-l" className="stack" style={{ gap: 8 }}>
              <h3 id="pace-l">Session pace</h3>
              <div className="seg">
                {(['gentle', 'balanced', 'steady'] as const).map(k => <button key={k} type="button" aria-pressed={p.session_pace === k} onClick={() => patch({ session_pace: k })}>{k[0].toUpperCase() + k.slice(1)}</button>)}
              </div>
              <span className="small muted">{PACE[p.session_pace]}</span>
            </div>
            <div role="group" aria-labelledby="app-l" className="stack" style={{ gap: 8 }}>
              <h3 id="app-l">Appearance</h3>
              <div className="seg">
                <button type="button" aria-pressed={p.appearance === 'light'} onClick={() => patch({ appearance: 'light' })}>Soft light</button>
                <button type="button" aria-pressed={p.appearance === 'dark'} onClick={() => patch({ appearance: 'dark' })}>Dark</button>
              </div>
              <span className="small muted">{p.appearance === 'dark' ? 'Dark' : 'Soft light'} selected</span>
            </div>
          </Card>

          <h2>Notifications</h2>
          <Card style={{ padding: '4px 16px' }}>
            {([['daily_checkin', 'Daily check-in', 'A gentle daily prompt to check in with yourself.'], ['activity_reminders', 'Activity reminders', 'Encouragement to keep your rhythm.'], ['session_reminders', 'Session reminders', 'A little nudge before your next session.']] as const).map(([k, t, d]) => (
              <div className="set" key={k}><div><h3>{t}</h3><span className="small muted">{d}</span></div>
                <Toggle on={p.notifications[k]} label={t} onChange={v => patch({ notifications: { [k]: v } })} /></div>
            ))}
            <div className="set" style={{ alignItems: 'flex-start', flexDirection: 'column', gap: 8 }}>
              <div><h3>Quiet hours</h3><span className="small muted">Do not disturb · {hm(p.quiet_hours.start)} – {hm(p.quiet_hours.end)}</span></div>
              <div className="row" style={{ gap: 12, width: '100%' }}>
                <label className="f" style={{ flex: 1, fontWeight: 500 }}>From<input className="in" type="time" value={p.quiet_hours.start} onChange={e => e.target.value && patch({ quiet_hours: { start: e.target.value } })} /></label>
                <label className="f" style={{ flex: 1, fontWeight: 500 }}>Until<input className="in" type="time" value={p.quiet_hours.end} onChange={e => e.target.value && patch({ quiet_hours: { end: e.target.value } })} /></label>
              </div>
            </div>
          </Card>

          <h2 id="trusted">Trusted person</h2>
          <Card className="stack" style={{ gap: 10 }}>
            {tc && !editContact ? (
              <>
                <div className="row"><span className="ic"><Icon name="phone" /></span><div style={{ flex: 1 }}><h3>{tc.name}</h3><span className="small muted">{tc.phone || 'No phone saved'}</span></div></div>
                {tc.note && <p className="small ink2">{tc.note}</p>}
                <div className="row"><button className="btn outline sm" onClick={() => setEditContact(true)}>Edit</button><button className="btn text sm danger" onClick={removeContact}>Remove</button></div>
              </>
            ) : (
              <form className="stack" style={{ gap: 10 }} onSubmit={saveContact}>
                <p className="small muted">Someone you could reach in a hard moment. They’ll show on the crisis page, with a call link.</p>
                <label className="f">Name<input className="in" value={contact.name} maxLength={80} onChange={e => setContact({ ...contact, name: e.target.value })} /></label>
                <label className="f">Phone<input className="in" type="tel" inputMode="tel" value={contact.phone} maxLength={30} onChange={e => setContact({ ...contact, phone: e.target.value })} /></label>
                <label className="f">Note (optional)<input className="in" value={contact.note} maxLength={200} placeholder="e.g. Ask her to stay with me" onChange={e => setContact({ ...contact, note: e.target.value })} /></label>
                <div className="row"><button className="btn primary" type="submit">Save trusted person</button>{tc && <button type="button" className="btn text auto" onClick={() => { setEditContact(false); setContact(tc) }}>Cancel</button>}</div>
              </form>
            )}
          </Card>

          <h2>Privacy & support</h2>
          <Card style={{ padding: '4px 16px' }}>
            <button className="set" onClick={exportData}><div><h3>Export my data</h3><span className="small muted">Download entries, check-ins and reports</span></div><Icon name="chev" /></button>
            {exportMsg && <p className="small muted" role="status">{exportMsg}</p>}
            <button className="set" onClick={() => { setDelOpen(true); setPw(''); setDelErr('') }}><div><h3>Delete account & data</h3><span className="small muted">Review before confirming deletion</span></div><Icon name="chev" /></button>
            <Link className="set" to="/crisis"><div><h3>Help & support</h3><span className="small muted">Get in touch or open your safety plan</span></div><Icon name="chev" /></Link>
          </Card>
          <button className="btn outline" onClick={async () => { await logout(); applyTheme('light'); nav('/welcome', { replace: true }) }}>Sign out</button>
          <p className="tiny muted">hawen is AI-guided support, not emergency care. If you feel unsafe, open Crisis Help.</p>

          {delOpen && (
            <div className="scrim" onClick={() => setDelOpen(false)}>
              <form className="sheet" role="dialog" aria-modal="true" aria-label="Delete account and data" onClick={e => e.stopPropagation()} onSubmit={deleteAll}>
                <div className="grab" />
                <h2>Delete your account and data?</h2>
                <p className="small ink2">This removes your assessment, plan, sessions, journal and check-ins. It can’t be undone. Enter your password to confirm.</p>
                <label className="f">Password<input className="in" type="password" autoComplete="current-password" value={pw} onChange={e => setPw(e.target.value)} autoFocus /></label>
                {delErr && <p className="err" role="alert">{delErr}</p>}
                <button className="btn primary" style={{ background: 'var(--crisis)' }} disabled={!pw || delBusy}>{delBusy ? 'Deleting…' : 'Delete everything'}</button>
                <button type="button" className="btn text" onClick={() => setDelOpen(false)}>Keep my account</button>
              </form>
            </div>
          )}
        </>
      )}
    </Shell>
  )
}
