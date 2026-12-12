import { Link } from 'react-router-dom'
import { Shell } from '../components/Shell'
import { Icon } from '../components/ui'

export default function Welcome() {
  return (
    <Shell variant="public" tabs={false}>
      <div className="welcome" style={{ position: 'fixed', inset: 0, zIndex: -1 }} />
      <div style={{ display: 'grid', placeItems: 'center', padding: '36px 0 10px' }}>
        <svg width="140" height="94" aria-hidden="true"><use href="#leaf" /></svg>
      </div>
      <div style={{ flex: 1 }} />
      <h1 style={{ fontSize: 40 }}>A little space for you.</h1>
      <p className="muted" style={{ fontSize: 17 }}>Feel heard. Find your rhythm. Take one gentle step toward feeling better.</p>
      <p className="muted" style={{ marginTop: 8 }}>Choose how you’d like to sign in</p>
      <button className="sbtn" disabled aria-label="Continue with Google, coming soon"><Icon name="google" className="icon" />Continue with Google <small>Coming soon</small></button>
      <button className="sbtn" disabled aria-label="Continue with Apple, coming soon"><Icon name="apple" className="icon" />Continue with Apple <small>Coming soon</small></button>
      <Link to="/signin" className="sbtn"><Icon name="mail" />Continue with Email</Link>
      <p style={{ textAlign: 'center', color: 'var(--green-ink)' }}>No account yet?<br /><Link to="/signup" style={{ fontWeight: 600, display: 'inline-block', padding: '8px 0' }}>Create one in a minute</Link></p>
      <p className="tiny muted" style={{ textAlign: 'center' }}>AI-guided wellbeing support, not emergency care. Your pace. Your choice.</p>
    </Shell>
  )
}
