import { ReactNode, useEffect, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { useAuth } from '../auth'
import { CrisisSheet } from './CrisisSheet'
import { Icon } from './ui'
import { crisisListen } from '../theme'

type Variant = 'patient' | 'clinician' | 'public'
const PATIENT_TABS = [
  { to: '/home', label: 'Home', icon: 't-home', match: (p: string) => /^\/(home|assessment)/.test(p) },
  { to: '/therapy', label: 'Therapy', icon: 't-ther', match: (p: string) => /^\/(therapy|plan|talk)/.test(p) },
  { to: '/activities', label: 'Activities', icon: 't-act', match: (p: string) => /^\/(activities|journal)/.test(p) },
  { to: '/progress', label: 'Progress', icon: 't-prog', match: (p: string) => p.startsWith('/progress') },
  { to: '/profile', label: 'Profile', icon: 't-prof', match: (p: string) => p.startsWith('/profile') || p.startsWith('/crisis') },
]
const CLIN_TABS = [
  { to: '/review', label: 'Home', icon: 't-home', match: (p: string) => p === '/review' },
  { to: '/review/patients', label: 'Patients', icon: 't-pat', match: (p: string) => p.startsWith('/review/') },
  { to: '/profile', label: 'Profile', icon: 't-prof', match: (p: string) => p.startsWith('/profile') },
]

interface Props {
  variant?: Variant
  back?: string | boolean | (() => void)
  tabs?: boolean // show bottom tab bar on mobile (sidebar always shows on desktop)
  chat?: boolean
  children: ReactNode
}

export function Shell({ variant, back, tabs = true, chat, children }: Props) {
  const { user } = useAuth()
  const v: Variant = variant ?? (user?.role === 'clinician' ? 'clinician' : user ? 'patient' : 'public')
  const loc = useLocation()
  const nav = useNavigate()
  const [crisis, setCrisis] = useState(false)
  useEffect(() => {
    return crisisListen(() => setCrisis(true))
  }, [])
  const items = v === 'clinician' ? CLIN_TABS : v === 'patient' ? PATIENT_TABS : []
  const goBack = () => (typeof back === 'function' ? back() : typeof back === 'string' ? nav(back) : nav(-1))

  return (
    <div className={`shell ${v === 'public' ? 'nosidebar' : ''}`}>
      {items.length > 0 && (
        <aside className="side" aria-label="Main navigation">
          <div className="brand">hawen</div>
          {items.map(t => (
            <Link key={t.to} to={t.to} className={`nav ${t.match(loc.pathname) ? 'on' : ''}`} aria-current={t.match(loc.pathname) ? 'page' : undefined}>
              <Icon name={t.icon} />{t.label}
            </Link>
          ))}
        </aside>
      )}
      <div className={`col ${chat ? 'chat-page' : ''}`}>
        <header className="top">
          {back ? (
            <button className="iconbtn" onClick={goBack} aria-label="Back"><Icon name="back" /></button>
          ) : (
            <span className={`brand ${v === 'public' ? '' : 'mob'}`}>hawen</span>
          )}
          {v !== 'clinician' && (
            <button className="crisis" onClick={() => setCrisis(true)} aria-haspopup="dialog"><Icon name="heart" />Crisis Help</button>
          )}
        </header>
        <main className="page">{children}</main>
        {tabs && items.length > 0 && (
          <nav className="tabbar" aria-label="Main navigation">
            {items.map(t => (
              <Link key={t.to} to={t.to} className={`tab ${t.match(loc.pathname) ? 'on' : ''}`} aria-current={t.match(loc.pathname) ? 'page' : undefined}>
                <i><Icon name={t.icon} /></i>{t.label}
              </Link>
            ))}
          </nav>
        )}
      </div>
      {crisis && <CrisisSheet onClose={() => setCrisis(false)} />}
    </div>
  )
}
