import { useEffect } from 'react'
import { Link } from 'react-router-dom'
import { api, Crisis } from '../api'
import { useLoad } from '../hooks'
import { Card, Icon } from './ui'

export function useCrisis() {
  const { data } = useLoad<Crisis>(() => api.crisis(), [])
  // Fallback numbers so help is never blank if the request fails (Egypt).
  return data ?? { country: 'EG', emergency: { label: 'Ambulance', number: '123' }, hotline: { label: 'Egypt mental-health hotline', number: '16328' } }
}

export function CrisisBody({ full }: { full?: boolean }) {
  const c = useCrisis()
  return (
    <>
      <Card className="stack" style={{ gap: 6 }}>
        <span className="eyebrow">If you’re in immediate danger</span>
        <h2>Get help now in Egypt</h2>
        <p className="small ink2">For immediate danger, call {c.emergency.label.toLowerCase()} <b>{c.emergency.number}</b> or go to the nearest emergency department. If you can, ask someone you trust to stay with you.</p>
      </Card>
      <a className="btn primary" href={`tel:${c.hotline.number}`}><Icon name="phone" />Call {c.hotline.number} · {c.hotline.label}</a>
      <a className="btn outline" href={`tel:${c.emergency.number}`}>Call {c.emergency.number} · {c.emergency.label}</a>
      {!full && c.trusted_contact && (c.trusted_contact.phone
        ? <a className="btn outline" href={`tel:${c.trusted_contact.phone}`}><Icon name="phone" />Call {c.trusted_contact.name} · trusted person</a>
        : <p className="small muted">Reach {c.trusted_contact.name}, your trusted person.</p>)}
      {full && (
        <>
          <h3 style={{ marginTop: 6 }}>Reach someone you trust</h3>
          {c.trusted_contact
            ? (c.trusted_contact.phone
              ? <a className="card row" href={`tel:${c.trusted_contact.phone}`}><span className="ic"><Icon name="phone" /></span><div style={{ flex: 1 }}><h3>{c.trusted_contact.name} · Trusted person</h3><span className="tiny muted">Call or message{c.trusted_contact.note ? ` · ${c.trusted_contact.note}` : ' · Ask them to stay with you'}</span></div><Icon name="chev" /></a>
              : <Card className="row"><span className="ic"><Icon name="phone" /></span><div><h3>{c.trusted_contact.name} · Trusted person</h3><span className="tiny muted">Message them · {c.trusted_contact.note || 'Ask them to stay with you'}</span></div></Card>)
            : <Link className="card row" to="/profile#trusted"><span className="ic"><Icon name="phone" /></span><div style={{ flex: 1 }}><h3>Add a trusted person</h3><span className="tiny muted">Someone you could reach in a hard moment</span></div><Icon name="chev" /></Link>}
          <p className="small muted">“I’m having a hard time and don’t feel safe alone. Can you stay with me or help me get support?”</p>
          <h3>While you connect with support</h3>
          <Link className="card row" to="/activities/grounding"><span className="ic"><Icon name="spark" /></span><div><h3>Grounding · Two-minute arrival</h3><span className="tiny muted">Feel your feet and notice what’s around you.</span></div></Link>
          <Link className="card row" to="/activities/mindfulness"><span className="ic"><Icon name="wave" /></span><div><h3>Breathing · Evening exhale</h3><span className="tiny muted">A comfortable, unforced breath. Stop if uncomfortable.</span></div></Link>
          <Link to="/profile#trusted" className="btn outline">Open my safety plan</Link>
        </>
      )}
    </>
  )
}

export function CrisisSheet({ onClose }: { onClose: () => void }) {
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', k)
    return () => window.removeEventListener('keydown', k)
  }, [onClose])
  return (
    <div className="scrim" onClick={onClose}>
      <div className="sheet" role="dialog" aria-modal="true" aria-label="Crisis help" onClick={e => e.stopPropagation()}>
        <div className="grab" />
        <span className="eyebrow">Crisis support</span>
        <h1 style={{ fontSize: 28 }}>You’re not alone</h1>
        <CrisisBody />
        <Link to="/crisis" className="btn text" onClick={onClose}>Open the full crisis page</Link>
        <Link to="/profile#trusted" className="btn text" onClick={onClose}>Open my safety plan</Link>
        <button className="btn text" onClick={onClose}>Close</button>
      </div>
    </div>
  )
}
