import { Link } from 'react-router-dom'
import { api, Milestone, Progress as ProgressData } from '../api'
import { Card, Chip, Eyebrow, Icon, PageError, PageLoading } from '../components/ui'
import { Shell } from '../components/Shell'
import { useLoad, useMedia } from '../hooks'
import { when } from '../util'

const startWeek = (m: Milestone): number | null => {
  if (typeof m.start === 'number') return m.start
  const n = parseInt(String(m.weeks ?? ''), 10)
  return isNaN(n) ? null : n
}
const endWeek = (m: Milestone): number | null => {
  if (typeof m.end === 'number') return m.end
  const parts = String(m.weeks ?? '').split(/[–-]/)
  const n = parseInt(parts[parts.length - 1], 10)
  return isNaN(n) ? null : n
}
const sub = (m: Milestone) => {
  const bits: string[] = []
  if (m.weeks) bits.push(`${String(m.weeks).includes('–') ? 'Wks' : 'Wk'} ${m.weeks}`)
  if (m.date) bits.push(when(m.date))
  if (m.focus) bits.push(m.focus)
  return bits.join(' · ')
}

interface Pin { m: Milestone; week: number; up: boolean; idx: number }

function placePins(ms: Milestone[], n: number, current: number): Pin[] {
  const wk = (m: Milestone) => {
    const w = m.status === 'now' ? current : m.key === 'assessment' || m.key === 'plan' ? 1 : m.status === 'done' ? endWeek(m) ?? 1 : startWeek(m) ?? n
    return Math.min(n, Math.max(1, w))
  }
  return ms.map((m, idx) => ({ m, week: wk(m), idx })).sort((a, b) => a.week - b.week || a.idx - b.idx).map((p, i) => ({ ...p, up: i % 2 === 0 }))
}

const Glyph = ({ kind, x, y, s, label }: { kind: 'check' | 'star' | 'flag' | 'num'; x: number; y: number; s: number; label?: string }) => {
  const f = s / 20
  if (kind === 'check') return <path transform={`translate(${x - 10 * f} ${y - 10 * f}) scale(${f})`} d="M5 10.5l3.2 3L15 6.5" fill="none" stroke="#fff" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
  if (kind === 'star') return <path transform={`translate(${x} ${y - 1}) scale(${f * 1.05})`} d="M0-8l2.4 5 5.5.7-4 3.8 1 5.4L0 4.2-4.9 6.9l1-5.4-4-3.8 5.5-.7z" fill="#fff" />
  if (kind === 'flag') return <path transform={`translate(${x - 8 * f} ${y - 9 * f}) scale(${f})`} d="M4 2v15M4 3h9l-2 3.5 2 3.5H4" fill="var(--green)" stroke="var(--green)" strokeWidth="1.4" strokeLinejoin="round" />
  return <text x={x} y={y + 6} textAnchor="middle" fontSize={s * 0.9} fontWeight="600" fill="var(--green-ink)" fontFamily="Inter">{label}</text>
}

function RoadGraph({ d, desktop }: { d: ProgressData; desktop: boolean }) {
  const N = Math.max(2, d.weeks_total)
  const pts = [...d.points].sort((a, b) => a.week - b.week)
  const hasPts = pts.length > 0
  const sparse = pts.length < 2
  const W = desktop ? 880 : 340, H = desktop ? 520 : 420
  const padL = desktop ? 80 : 50, padR = desktop ? 40 : 22, padT = desktop ? 100 : 56, padB = desktop ? 56 : 66
  const xa = padL + (desktop ? 46 : 34), xb = W - padR
  const x = (w: number) => xa + ((w - 1) / (N - 1)) * (xb - xa)
  const yTop = padT, yBot = H - padB
  const bandLo = yBot - 0.2 * (yBot - yTop), bandHi = yTop + 0.2 * (yBot - yTop)
  const y = (lvl: number) => bandLo - (Math.max(0, Math.min(100, lvl)) / 100) * (bandLo - bandHi)
  const levelAt = (w: number) => {
    if (!hasPts) return 50
    if (w <= pts[0].week) return pts[0].level
    for (let i = 1; i < pts.length; i++) if (w <= pts[i].week) {
      const a = pts[i - 1], b = pts[i]; return a.level + ((b.level - a.level) * (w - a.week)) / (b.week - a.week)
    }
    return pts[pts.length - 1].level
  }
  const r = desktop ? 18 : 15
  const road = desktop ? 26 : 18
  const startC = { x: xa - (desktop ? 56 : 36), y: y(levelAt(1)) + (desktop ? 18 : 12) }
  const last = hasPts ? pts[pts.length - 1] : { week: 1, level: 50 }
  const donePath = hasPts ? `M${startC.x},${startC.y} ${pts.map(p => `L${x(p.week)},${y(p.level)}`).join(' ')}` : ''
  const futureStart = hasPts ? { x: x(last.week), y: y(last.level) } : startC
  const futurePath = `M${futureStart.x},${futureStart.y} L${x(N)},${futureStart.y}`
  const pins = placePins(d.milestones, N, d.current_week)
  const showWeek = (w: number) => desktop || w === 1 || w === N || w === d.current_week || w % 3 === 0
  const near = desktop ? 70 : 54, far = desktop ? 161 : 104
  const cyMin = r + 6, cyMax = H - padB - r - 8
  const placed: { px: number; slot: string }[] = []
  const lastEnd: Record<string, number> = { up1: -1e9, dn1: -1e9, up2: -1e9, dn2: -1e9 }
  const cyFor = (slot: string, py: number) => slot.startsWith('up') ? py - (slot.endsWith('2') ? far : near) : py + (slot.endsWith('2') ? far : near)
  const inBounds = (slot: string, py: number) => { const c = cyFor(slot, py); return c >= cyMin && c <= cyMax }
  const choose = (i: number, px: number, py: number, wEst: number, flip: boolean) => {
    const order = i % 2 === 0 ? ['up1', 'dn1', 'up2', 'dn2'] : ['dn1', 'up1', 'dn2', 'up2']
    const left = flip ? px - r - 10 - wEst : px - r
    const clear = (k: string) => {
      if (!inBounds(k, py)) return false
      if (desktop) {
        if (lastEnd[k] > left) return false
        if (k.endsWith('2') && lastEnd[k.replace('2', '1')] > left) return false
        return true
      }
      return placed.every(p => {
        const dx = Math.abs(p.px - px)
        if (p.slot === k) return dx >= 2 * r + 6
        if (p.slot.slice(0, 2) === k.slice(0, 2)) return dx >= r + 3
        return true
      })
    }
    let pick = order.find(clear)
    if (!pick) {
      const okb = order.filter(k => inBounds(k, py))
      const pool = okb.length ? okb : order
      const score = (k: string) => desktop ? -lastEnd[k] : Math.min(...placed.filter(p => p.slot.slice(0, 2) === k.slice(0, 2)).map(p => Math.abs(p.px - px)), 999)
      pick = pool.reduce((a, k) => (score(k) > score(a) ? k : a))
    }
    placed.push({ px, slot: pick })
    lastEnd[pick] = flip ? px + r : px + r + 10 + wEst
    return pick
  }
  const labels: JSX.Element[] = []
  const pinEls = pins.map(({ m, week }, pi) => {
    const px = x(week), py = y(levelAt(week))
    const labelTxt = Math.max(m.title.length * 7.6, (sub(m).length + (m.status === 'now' ? 14 : 0)) * 6.4)
    const flip = desktop && px > W - 230
    const slot = choose(pi, px, py, labelTxt, flip)
    const cy = Math.max(cyMin, Math.min(cyMax, cyFor(slot, py)))
    const done = m.status === 'done', now = m.status === 'now'
    const kind = done ? 'check' : now ? 'star' : m.key === 'staying_well' ? 'flag' : 'num'
    const ord = ['getting_going', 'understanding', 'building', 'staying_well'].indexOf(m.key) + 1
    if (desktop) labels.push(
      <g key={m.key + 'l'} className="halo">
        <text className="gl" x={flip ? px - r - 10 : px + r + 10} y={cy - 2} textAnchor={flip ? 'end' : 'start'}>{m.title}</text>
        <text className="gs" x={flip ? px - r - 10 : px + r + 10} y={cy + 18} textAnchor={flip ? 'end' : 'start'}>{now ? `${sub(m) ? sub(m) + ' · ' : ''}you are here` : done && m.practices_total ? `${sub(m)} · ${m.practices_done}/${m.practices_total} practices` : sub(m)}</text>
      </g>)
    return (
      <g key={m.key}>
        <line x1={px} x2={px} y1={py} y2={cy + (cy < py ? r : -r)} stroke={done || now ? 'var(--green-ink)' : 'var(--green-soft)'} strokeWidth="3" />
        <circle cx={px} cy={cy} r={r} fill={done || now ? 'var(--green)' : 'var(--pin-bg)'} stroke={now ? '#1F2B25' : done ? 'var(--green)' : 'var(--green-soft)'} strokeWidth={now ? 3.5 : 3} />
        <Glyph kind={kind as any} x={px} y={cy} s={r * 1.2} label={ord ? String(ord) : '•'} />
      </g>
    )
  })
  const weekLabel = (w: number) => desktop ? `Wk ${w}` : String(w)

  return (
    <div className="graph">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`Your roadmap over ${N} weeks. ${hasPts ? `You have ${pts.length} weekly check-in${pts.length === 1 ? '' : 's'}.` : 'No weekly check-in yet.'}`}>
        {[[yTop, 'Lighter'], [(yTop + yBot) / 2, ''], [yBot, 'Heavier']].map(([gy, lab], i) => (
          <g key={i}>
            <line x1={padL - (desktop ? 0 : 6)} x2={W - padR + 10} y1={gy as number} y2={gy as number} stroke="var(--outline)" strokeDasharray="3 5" opacity=".7" />
            {lab && <text className="gtext" x={desktop ? 10 : 4} y={(gy as number) - 6}>{lab as string}</text>}
          </g>
        ))}
        <path d={futurePath} stroke="var(--road-future)" strokeWidth={road} strokeLinecap="round" fill="none" />
        <path d={futurePath} stroke="var(--pin-bg)" strokeWidth="2" strokeDasharray="10 8" fill="none" opacity=".8" />
        {hasPts && <>
          <path d={donePath} stroke="var(--road)" strokeWidth={road} strokeLinecap="round" strokeLinejoin="round" fill="none" />
          <path d={donePath} stroke="#fff" strokeWidth="2" strokeDasharray="8 7" strokeLinecap="round" strokeLinejoin="round" fill="none" opacity=".9" />
        </>}
        {!desktop && <text className="gtext" x={4} y={H - padB + 28}>Week</text>}
        {Array.from({ length: N }, (_, i) => i + 1).filter(showWeek).map(w => (
          <text key={w} className={`gtext ${w === d.current_week ? 'strong' : ''}`} x={x(w)} y={H - padB + 28} textAnchor="middle" style={w === d.current_week ? { fontWeight: 800, fontSize: desktop ? 12.5 : 13 } : undefined}>{weekLabel(w)}</text>
        ))}
        <text className="gtext strong" x={x(d.current_week)} y={H - padB + 46} textAnchor="middle">You are here</text>
        {pinEls}
        {labels}
        {hasPts && pts.map(p => <circle key={p.week} cx={x(p.week)} cy={y(p.level)} r={desktop ? 8 : 6} fill="#fff" stroke="var(--green)" strokeWidth="2.5" />)}
        <circle cx={startC.x} cy={startC.y} r={desktop ? 24 : 19} fill="var(--pin-bg)" stroke="var(--green)" strokeWidth="3" />
        <text x={startC.x} y={startC.y - 2} textAnchor="middle" fontSize={desktop ? 10.5 : 8.5} fontWeight="700" fill="var(--green-ink)" fontFamily="Inter">START</text>
        <text x={startC.x} y={startC.y + (desktop ? 10 : 8)} textAnchor="middle" fontSize={desktop ? 10.5 : 8.5} fontWeight="700" fill="var(--green-ink)" fontFamily="Inter">HERE</text>
      </svg>
    </div>
  )
}

function MilestoneList({ ms, hidden }: { ms: Milestone[]; hidden?: boolean }) {
  return (
    <Card className={`list mlist ${hidden ? 'sr' : ''}`} style={{ padding: '4px 16px' }} >
      <ul style={{ listStyle: 'none' }} aria-label="Milestones">
        {ms.map((m, i) => (
          <li key={m.key} className="item" style={{ opacity: m.status === 'next' ? 0.8 : 1 }}>
            <span className={`mbadge ${m.status}`}>{m.status === 'done' ? <Icon name="check" /> : m.status === 'now' ? '★' : (['getting_going', 'understanding', 'building', 'staying_well'].indexOf(m.key) + 1 || i + 1)}</span>
            <div style={{ flex: 1 }}><h3>{m.title}</h3><span className="tiny muted">{sub(m)}</span></div>
            {m.status === 'now' && <span className="chip" style={{ background: 'var(--green)', color: '#fff' }}>You are here</span>}
            {m.status === 'done' && m.practices_total ? <Chip kind="out">{m.practices_done}/{m.practices_total} ✓</Chip> : null}
          </li>
        ))}
      </ul>
    </Card>
  )
}

export function Progress() {
  const { data, error, loading, reload } = useLoad<ProgressData>(() => api.progress(), [])
  const desktop = useMedia('(min-width:1100px)')
  return (
    <Shell>
      <h1>Your growth roadmap</h1>
      {desktop && <p className="muted" style={{ marginTop: -8 }}>Each point is a week, placed by how you’ve been feeling. Pins mark where you are in your plan.</p>}
      {loading && !data && <PageLoading />}
      {error && !data && <PageError error={error} reload={reload} />}
      {data && (
        <>
          <div className="row" style={{ flexWrap: 'wrap', gap: 8 }}>
            <Chip>{data.chips.week_of}</Chip>
            <Chip>{data.chips.practices_done} practice{data.chips.practices_done === 1 ? '' : 's'} done</Chip>
            {data.chips.trend && <Chip>{data.chips.trend} ↑</Chip>}
          </div>
          <RoadGraph d={data} desktop={desktop} />
          {data.points.length < 2 && (
            <Card mint className="stack" style={{ gap: 8 }}>
              <Eyebrow>{data.has_checkin ? 'Next step' : 'Start here'}</Eyebrow>
              <h2>{data.has_checkin ? 'Add this week’s point' : 'Take your first weekly check-in'}</h2>
              <p className="small ink2">Your road is drawn from short weekly check-ins. Each one adds a point, placed by how light or heavy the week felt. The road ahead stays faded until you get there.</p>
              <Link to="/checkin" className="btn primary">{data.has_checkin ? 'Take this week’s check-in' : 'Take your first weekly check-in'}</Link>
            </Card>
          )}
          <MilestoneList ms={data.milestones} hidden={desktop} />
          {data.points.length >= 2 && <Link to="/checkin" className="btn primary">Take this week’s check-in</Link>}
          <Card className="stack" style={{ gap: 8 }}>
            <h2 style={{ fontSize: 20 }}>Session feedback</h2>
            {data.feedback.length === 0 && <p className="small muted">After a session you can tell us how it felt. It will show up here.</p>}
            {data.feedback.map(f => (
              <div key={f.session_number} className="row between" style={{ alignItems: 'flex-start' }}>
                <div><h3>Session {f.session_number}</h3>{f.note && <p className="small ink2">“{f.note}”</p>}</div>
                <span className="small" aria-label={`Rated ${f.rating} out of 5`} style={{ color: 'var(--green-ink)', fontWeight: 600, whiteSpace: 'nowrap' }}>{f.rating} of 5 helpful</span>
              </div>
            ))}
          </Card>
          <p className="tiny muted">Higher on the road means a lighter week. A professional can help you read it. This is not a diagnosis.</p>
        </>
      )}
    </Shell>
  )
}
