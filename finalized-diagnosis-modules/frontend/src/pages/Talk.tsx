import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, TalkView } from '../api'
import { Chat, ChatMsg } from '../components/Chat'
import { Card, Eyebrow, PageError, PageLoading } from '../components/ui'
import { Shell } from '../components/Shell'
import { useLoad } from '../hooks'
import { openCrisis } from '../theme'

export function Talk() {
  const { data, setData, error, loading, reload } = useLoad<TalkView>(() => api.talk(), [])
  const [pending, setPending] = useState<string | null>(null)
  const messages: ChatMsg[] = useMemo(() => {
    const out: ChatMsg[] = (data?.messages ?? []).map(m => ({ role: m.speaker === 'patient' ? 'me' : 'ai', text: m.text, saved: m.speaker === 'patient' }))
    if (pending) out.push({ role: 'me', text: pending })
    return out
  }, [data, pending])

  async function send(text: string) {
    setPending(text)
    try {
      const r = await api.sendTalk(text)
      setData(r)
      if (r.safety) openCrisis()
    } finally { setPending(null) }
  }

  return (
    <Shell back="/therapy" tabs={false} chat>
      <Eyebrow>Between sessions</Eyebrow>
      <h1>Talk it through</h1>
      {data && <div className="talk-note"><p className="small ink2">{data.note}</p></div>}
      {loading && !data && <PageLoading />}
      {error && !data && <PageError error={error} reload={reload} />}
      {data && (
        <Chat messages={messages} aiLabel="Guide" canReply thinking={false} placeholder="Share your thoughts…" onSend={send}
          footer={<div className="row" style={{ flexWrap: 'wrap', gap: 8 }}>
            <Link className="chip out" style={{ minHeight: 44, padding: '0 16px', fontSize: 14 }} to="/activities/grounding">Grounding · 2 min</Link>
            <Link className="chip out" style={{ minHeight: 44, padding: '0 16px', fontSize: 14 }} to="/journal">Open journal</Link>
          </div>} />
      )}
      {data && <Card className="tiny muted" style={{ padding: 10 }}>For urgent support, use Crisis Help at the top of the page.</Card>}
    </Shell>
  )
}
