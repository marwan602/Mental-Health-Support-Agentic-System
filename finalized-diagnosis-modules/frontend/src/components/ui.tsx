import { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { ApiError } from '../api'

export const Icon = ({ name, className = 'icon' }: { name: string; className?: string }) => (
  <svg className={className} aria-hidden="true"><use href={`#${name}`} /></svg>
)

export const Card = ({ children, mint, className = '', style }: { children: ReactNode; mint?: boolean; className?: string; style?: React.CSSProperties }) => (
  <div className={`card ${mint ? 'mint' : ''} ${className}`} style={style}>{children}</div>
)

export const Chip = ({ children, kind = '' }: { children: ReactNode; kind?: '' | 'out' | 'warn' }) => <span className={`chip ${kind}`}>{children}</span>

export function Banner({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="card warn stack" style={{ gap: 10 }} role="status">
      <div className="row"><span className="typing"><i /><i /><i /></span><h3>{title}</h3></div>
      <p className="small">{children}</p>
    </div>
  )
}

export const Skeleton = ({ h = 96 }: { h?: number }) => <div className="skel" style={{ height: h }} aria-hidden="true" />

export function PageLoading({ text = 'Just a moment…' }: { text?: string }) {
  return (
    <div className="stack" role="status" aria-live="polite">
      <Skeleton h={44} /><Skeleton h={130} /><Skeleton h={90} />
      <p className="small muted">{text}</p>
    </div>
  )
}

export function PageError({ error, reload }: { error?: ApiError | null; reload?: () => void }) {
  return (
    <Card>
      <h3>We couldn’t load this page</h3>
      <p className="small muted" style={{ margin: '6px 0 10px' }}>{error?.message || 'Something went wrong on our side.'}</p>
      <a href="" className="linkbtn" onClick={e => { e.preventDefault(); reload ? reload() : window.location.reload() }}>Reload</a>
    </Card>
  )
}

export const Eyebrow = ({ children, style }: { children: ReactNode; style?: React.CSSProperties }) => <span className="eyebrow" style={style}>{children}</span>

export const AiLabel = () => <Eyebrow>AI-generated · Provisional</Eyebrow>

export const ButtonLink = ({ to, children, kind = 'primary', disabled }: { to: string; children: ReactNode; kind?: 'primary' | 'outline' | 'text'; disabled?: boolean }) =>
  disabled ? <span className={`btn ${kind} disabled`} aria-disabled="true">{children}</span> : <Link to={to} className={`btn ${kind}`}>{children}</Link>

export function Placeholder({ title, sub }: { title: string; sub: string }) {
  return (
    <>
      <h1>{title}</h1>
      <p className="muted" style={{ marginTop: -6 }}>{sub}</p>
      <Card mint style={{ padding: 22 }} className="stack">
        <svg width="60" height="40" aria-hidden="true"><use href="#leaf" /></svg>
        <Eyebrow>Coming in the next update</Eyebrow>
        <h2>We’re still growing this part</h2>
        <p className="small ink2">Your assessment, plan and sessions are ready to use. This space will fill in soon.</p>
      </Card>
    </>
  )
}

export function friendlyError(e: unknown): string {
  const err = e as ApiError
  if (err?.status === 0) return err.message
  return err?.message || 'Something went wrong. Your words are still here.'
}
