import { useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, CaseSection, PatientCase, PatientRow, Queue, QueueItem } from '../api'
import { Card, Chip, Icon, PageError, PageLoading } from '../components/ui'
import { Shell } from '../components/Shell'
import { useLoad } from '../hooks'
import { when } from '../util'
import { sourceWord } from './ReviewProgress'

export function itemLink(i: QueueItem): string {
  if (i.kind === 'plan') return `/review/patients/${i.patient_id}/plan`
  const id = i.assessment_id ?? i.session_id ?? i.id
  if (i.kind === 'assessment' && id) return `/review/assessments/${id}`
  if (i.kind === 'session' && id) return `/review/sessions/${id}`
  return `/review/patients/${i.patient_id}`
}

export function ReviewHome() {
  const { data, error, loading, reload } = useLoad<Queue>(() => api.queue(), [])
  return (
    <Shell>
      <h1>Review queue</h1>
      <p className="muted" style={{ marginTop: -8 }}>Assigned cases and follow-up</p>
      {loading && !data && <PageLoading />}
      {error && !data && <PageError error={error} reload={reload} />}
      {data && (
        <>
          <div className="tiles"><div className="tile"><b>{data.due}</b><span>Reviews due</span></div><div className="tile"><b>{data.done}</b><span>Reviews done</span></div></div>
          {(data.safety_flags?.length ?? 0) > 0 && (
            <section className="card rose stack" style={{ gap: 10 }} aria-label="Safety flags">
              <h2 style={{ fontSize: 20 }}>Safety flags</h2>
              {data.safety_flags!.map(f => (
                <div key={f.id} className="row between" style={{ flexWrap: 'wrap' }}>
                  <div style={{ minWidth: 0 }}><h3>{f.name}</h3><span className="small muted">From {sourceWord(f.source)} · {when(f.at)}</span></div>
                  <div className="row" style={{ gap: 8 }}>
                    <Link className="btn outline sm" to={`/review/patients/${f.patient_id}`}>Open</Link>
                    <button className="btn outline sm" onClick={async () => { await api.safetyHandled(f.id); reload() }}>Mark handled</button>
                  </div>
                </div>
              ))}
            </section>
          )}
          <h2 style={{ fontSize: 20 }}>Needs attention</h2>
          <Card className="desk-table" style={{ padding: '4px 16px' }}>
            {data.items.length === 0 && <p className="small muted" style={{ padding: 12 }}>Nothing needs your attention right now.</p>}
            {data.items.map((i, k) => (
              <div key={k} className="row between" style={{ padding: '14px 0', borderBottom: k < data.items.length - 1 ? '1px solid var(--line)' : 0 }}>
                <div style={{ minWidth: 0 }}><h3>{i.name}</h3><span className="small muted">{i.label}</span><div className="tiny muted">{i.status ? i.status.charAt(0).toUpperCase() + i.status.slice(1) : ''}</div></div>
                <div className="row" style={{ gap: 8, flex: 'none' }}><Chip>{/^due/i.test(i.due) ? i.due : `Due ${i.due}`}</Chip><Link className="btn outline sm" to={itemLink(i)} aria-label={`Open ${i.label} for ${i.name}`}>Open</Link></div>
              </div>
            ))}
          </Card>
          <h2 style={{ fontSize: 20 }}>Recent activity</h2>
          {data.recent.length === 0 ? <p className="small muted">No recent activity.</p> : data.recent.map((r, k) => (
            <Card key={k}><h3>{r.text}</h3><span className="tiny muted">{when(r.at)}</span></Card>
          ))}
          <p className="small muted">AI findings are provisional and require professional review.</p>
        </>
      )}
    </Shell>
  )
}

export function ReviewPatients() {
  const [filter, setFilter] = useState<'all' | 'assessment' | 'plan'>('all')
  const [q, setQ] = useState('')
  const { data, error, loading, reload } = useLoad<{ patients: PatientRow[] }>(() => api.patients(filter), [filter])
  const list = useMemo(() => (data?.patients ?? []).filter(p => p.name.toLowerCase().includes(q.trim().toLowerCase())), [data, q])
  return (
    <Shell>
      <h1>Assigned patients</h1>
      <label className="f"><span className="sr">Search patients</span>
        <input className="in" type="search" placeholder="Search patients" value={q} onChange={e => setQ(e.target.value)} /></label>
      <div className="row" role="group" aria-label="Filter">
        {(['all', 'assessment', 'plan'] as const).map(f => <button key={f} className="chip" aria-pressed={filter === f} onClick={() => setFilter(f)}>{f[0].toUpperCase() + f.slice(1)}</button>)}
      </div>
      {loading && !data && <PageLoading />}
      {error && !data && <PageError error={error} reload={reload} />}
      {data && (
        <Card className="list" style={{ padding: '4px 16px' }}>
          {list.length === 0 && <p className="small muted" style={{ padding: 12 }}>No patients match.</p>}
          {list.map(p => (
            <Link key={p.patient_id} to={`/review/patients/${p.patient_id}`} className="item" style={{ minHeight: 56 }}>
              <span className="ic" style={{ borderRadius: '50%' }}>{p.name.slice(0, 1)}</span>
              <div style={{ flex: 1 }}><h3>{p.name}</h3><span className="tiny muted">{p.status_line}</span></div>
              <Icon name="chev" />
            </Link>
          ))}
        </Card>
      )}
    </Shell>
  )
}

function sectionLink(pid: string, s: CaseSection): string {
  if (s.key === 'plan') return `/review/patients/${pid}/plan`
  const id = s.assessment_id ?? s.id
  if (s.key === 'assessment' && id) return `/review/assessments/${id}`
  return ''
}

export function ReviewCase() {
  const { pid = '' } = useParams()
  const nav = useNavigate()
  const { data, error, loading, reload } = useLoad<PatientCase>(() => api.patientCase(pid), [pid])
  return (
    <Shell>
      {loading && !data && <PageLoading />}
      {error && !data && <PageError error={error} reload={reload} />}
      {data && (
        <>
          <div className="tiny muted">Patients › {data.patient.name}</div>
          <h1>{data.patient.name}</h1>
          <p className="muted" style={{ marginTop: -8 }}>{data.patient.age ? `Age ${data.patient.age} · ` : ''}{data.case_status}</p>
          {data.sections.map(s => {
            const link = sectionLink(pid, s)
            return (
              <Card key={s.key} className="stack" style={{ gap: 8 }}>
                <div className="row between"><h3>{s.title}</h3><Chip kind="out">{s.status}</Chip></div>
                {s.key === 'sessions' && s.items?.map((it, k) => {
                  const sid = it.session_id ?? it.id
                  return <div key={k} className="row between"><span className="small">{it.title ?? `Session ${it.number ?? k + 1}`}</span>{sid && <Link className="btn outline sm" to={`/review/sessions/${sid}`}>Open</Link>}</div>
                })}
                {s.open && link && <button className="btn outline sm" onClick={() => nav(link)}>Open</button>}
              </Card>
            )
          })}
          <Card className="stack" style={{ gap: 8 }}>
            <div className="row between"><h3>Progress & feedback</h3><Chip kind="out">Weekly check-ins</Chip></div>
            <Link className="btn outline sm" to={`/review/patients/${pid}/progress`}>Open</Link>
          </Card>
        </>
      )}
    </Shell>
  )
}
