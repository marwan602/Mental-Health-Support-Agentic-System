import { KeyboardEvent, ReactNode, useEffect, useRef, useState } from 'react'
import { ApiError, newId } from '../api'
import { friendlyError, Icon } from './ui'

export interface ChatMsg { role: 'ai' | 'me'; text: string; saved?: boolean }

interface Props {
  messages: ChatMsg[]
  aiLabel?: string
  canReply: boolean        // state == awaiting_reply
  thinking: boolean        // show typing bubble
  thinkingText?: string
  placeholder?: string
  waitingText?: string
  onSend: (text: string, key: string) => Promise<void>
  onOutOfScope?: () => void
  footer?: ReactNode
}

/** Shared chat list + composer. Draft is only cleared after the server accepts the message. */
export function Chat({ messages, aiLabel = 'AI guide', canReply, thinking, thinkingText, placeholder = 'Write what’s on your mind…', waitingText = 'Waiting for the next question…', onSend, onOutOfScope, footer }: Props) {
  const [draft, setDraft] = useState('')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState('')
  const keyRef = useRef<{ key: string; text: string } | null>(null)
  const endRef = useRef<HTMLDivElement>(null)

  useEffect(() => { endRef.current?.scrollIntoView?.({ block: 'end' }) }, [messages.length, thinking])

  async function send() {
    const text = draft.trim()
    if (!text || !canReply || sending) return
    // one idempotency key per attempt, kept until the server answers
    if (!keyRef.current || keyRef.current.text !== text) keyRef.current = { key: newId(), text }
    setSending(true); setError('')
    try {
      await onSend(text, keyRef.current.key)
      keyRef.current = null
      setDraft('')
    } catch (e) {
      const err = e as ApiError
      if (err.code === 'OUT_OF_SCOPE_CONTENT' && onOutOfScope) { keyRef.current = null; onOutOfScope() }
      else {
        if (err.status && err.status < 500 && err.status !== 0) keyRef.current = null
        setError(friendlyError(e))
      }
    } finally { setSending(false) }
  }
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey && window.matchMedia('(min-width:1100px)').matches) { e.preventDefault(); send() }
  }
  const off = !canReply || sending

  return (
    <div className="chat-wrap">
      <div className="msgs" aria-live="polite" aria-label="Conversation" role="log">
        {messages.map((m, i) => (
          <div key={i} className={`bubble ${m.role}`}>
            {m.text}
            <div className="meta">{m.role === 'ai' ? aiLabel : `You${m.saved ? ' · Saved ✓' : ''}`}</div>
          </div>
        ))}
        {thinking && (
          <>
            <div className="bubble ai" style={{ padding: '14px 16px' }}><span className="typing"><i /><i /><i /></span></div>
            {thinkingText && <span className="tiny muted" style={{ marginTop: -6 }}>{thinkingText}</span>}
          </>
        )}
        <div ref={endRef} />
      </div>
      {footer}
      {error && <p className="err" role="alert">{error}</p>}
      <div className="composer">
        <label className="sr" htmlFor="chat-input">Your reply</label>
        <textarea id="chat-input" rows={1} value={draft} disabled={!canReply} placeholder={canReply ? placeholder : waitingText}
          onChange={e => setDraft(e.target.value)} onKeyDown={onKey} />
        <button className="send" onClick={send} disabled={off || !draft.trim()} aria-label="Send"><Icon name="up" /></button>
      </div>
      <p className="tiny muted desk-only">Enter to send · Shift+Enter for a new line</p>
    </div>
  )
}

export function EndSheet({ title, intro, body, onKeep, onEnd, ending, note, endLabel = 'End now', keepLabel = 'Keep going' }: { title: string; intro: string; body: string; onKeep: () => void; onEnd: () => void; ending?: boolean; note?: string; endLabel?: string; keepLabel?: string }) {
  return (
    <div className="scrim" onClick={onKeep}>
      <div className="sheet" role="dialog" aria-modal="true" aria-label={title} onClick={e => e.stopPropagation()}>
        <div className="grab" />
        <h2>{title}</h2>
        <p className="small muted" style={{ marginTop: -6 }}>{intro}</p>
        <div className="card mint" style={{ padding: 14 }}><p className="small ink2">{body}</p></div>
        {note && <p className="small" role="alert" style={{ color: 'var(--crisis)' }}>{note}</p>}
        <button className="btn primary" onClick={onKeep}>{keepLabel}</button>
        <button className="btn outline" onClick={onEnd} disabled={ending}>{ending ? 'Ending…' : endLabel}</button>
      </div>
    </div>
  )
}
