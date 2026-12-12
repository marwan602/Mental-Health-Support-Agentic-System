import { useNavigate } from 'react-router-dom'
import { useAuth } from '../auth'
import { Card } from '../components/ui'
import { Shell } from '../components/Shell'
import { PatientProfile } from './Profile'

export function Profile() {
  const { user, logout } = useAuth()
  const nav = useNavigate()
  if (user?.role === 'patient') return <PatientProfile />
  return (
    <Shell>
      <h1>Profile</h1>
      <Card className="stack" style={{ gap: 12 }}>
        <div className="row"><span className="ic" style={{ borderRadius: '50%', width: 48, height: 48 }}>{user?.name.slice(0, 1)}</span>
          <div><h2 style={{ fontSize: 20 }}>{user?.name}</h2><p className="small muted">{user?.email}</p>
            {user?.role === 'clinician' && <p className="tiny muted">Mental health professional</p>}</div></div>
      </Card>
      <button className="btn outline" onClick={async () => { await logout(); nav('/welcome', { replace: true }) }}>Sign out</button>
    </Shell>
  )
}
