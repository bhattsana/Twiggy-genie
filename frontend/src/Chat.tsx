import { Check, Loader2, Mic, Volume2, VolumeX, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { api, sse, type Cart, type Dish, type Preview } from './api'
import CartPanel, { Summary } from './Cart'

type Trace = { tool: string; input: unknown; ok?: boolean; summary?: string }
type Msg = { role: 'user' | 'assistant'; content: string; trace?: Trace[]; options?: Dish[]; preview?: Preview }
const IDEAS = ['Something spicy under ₹300', 'Vegetarian dinner without dairy under 350', 'Chicken biryani for two', 'Kuch teekha chahiye 300 ke andar']
const Speech = (window as any).SpeechRecognition ?? (window as any).webkitSpeechRecognition

export default function Chat() {
  const [messages, setMessages] = useState<Msg[]>([])
  const [cart, setCart] = useState<Cart | null>(null)
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [speak, setSpeak] = useState(false)
  const [error, setError] = useState('')
  const end = useRef<HTMLDivElement>(null)
  const watcher = useRef(new AbortController())

  useEffect(() => {
    watcher.current = new AbortController()
    api<Msg[]>('/api/chat/history').then(setMessages).catch(e => setError(e.message))
    api<Cart>('/api/cart').then(setCart).catch(e => setError(e.message))
    return () => watcher.current.abort()
  }, [])
  useEffect(() => { end.current?.scrollIntoView({ block: 'nearest' }) }, [messages])

  const patchLast = (fn: (m: Msg) => Msg) => setMessages(all => [...all.slice(0, -1), fn(all[all.length - 1])])
  const follow = (id: string) => sse(`/api/orders/${id}/events`, o => setMessages(all =>
    [...all, { role: 'assistant', content: `Order ${id}: ${o.status.replace(/_/g, ' ').toLowerCase()}` }]), undefined, watcher.current.signal).catch(() => {})

  async function send(message: string) {
    if (!message.trim() || busy) return
    setText(''); setError(''); setBusy(true)
    setMessages(all => [...all, { role: 'user', content: message }, { role: 'assistant', content: '', trace: [] }])
    let spoken = '', placed = ''
    try {
      await sse('/api/chat', e => {
        if (e.type === 'token') { spoken += e.text; patchLast(m => ({ ...m, content: m.content + e.text })) }
        if (e.type === 'tool_start') patchLast(m => ({ ...m, trace: [...m.trace!, { tool: e.tool, input: e.input }] }))
        if (e.type === 'tool_result') patchLast(m => ({ ...m, trace: m.trace!.map((t, i) => i === m.trace!.length - 1 ? { ...t, ok: e.ok, summary: e.summary } : t) }))
        if (e.type === 'options') patchLast(m => ({ ...m, options: e.data }))
        if (e.type === 'preview') { patchLast(m => ({ ...m, preview: e.data })); setCart(e.data) }
        if (e.type === 'cart') setCart(e.data)
        if (e.type === 'order') placed = e.data.order_id
        if (e.type === 'error' || e.type === 'notice') setError(e.text)
      }, { message })
      setCart(await api<Cart>('/api/cart'))
      if (speak) speechSynthesis.speak(new SpeechSynthesisUtterance(spoken.replace(/₹/g, 'rupees ')))
      if (placed) follow(placed)
    } catch (e) { setError((e as Error).message) } finally { setBusy(false) }
  }

  function listen() {
    const rec = new Speech()
    rec.lang = 'en-IN'
    rec.onresult = (e: any) => setText(e.results[0][0].transcript)  // shown for review, never auto-sent
    rec.onerror = () => setError('Could not hear you. Check microphone permission.')
    rec.start()
  }

  const last = messages.length - 1
  return <div className="grid gap-4 lg:grid-cols-[1fr_320px]">
    <section className="card flex min-h-[70vh] flex-col">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl">Ask Genie</h1>
        <div className="flex gap-2">
          <button className="btn-soft" aria-label="Read replies aloud" aria-pressed={speak} onClick={() => { speechSynthesis.cancel(); setSpeak(!speak) }}>{speak ? <Volume2 size={16} /> : <VolumeX size={16} />}</button>
          <button className="btn-soft" disabled={busy} onClick={() => api('/api/chat/history', 'DELETE').then(() => setMessages([]))}>New chat</button>
        </div>
      </div>
      <div className="my-4 flex-1 space-y-3 overflow-y-auto lg:max-h-[62vh]" aria-live="polite">
        {!messages.length && <div className="flex flex-wrap gap-2">{IDEAS.map(i => <button key={i} className="btn-soft" onClick={() => send(i)}>{i}</button>)}</div>}
        {messages.map((m, n) => <div key={n} className={m.role === 'user' ? 'ml-auto w-fit max-w-[85%] rounded-2xl bg-forest px-4 py-2 text-cream' : 'max-w-[95%]'}>
          {!!m.trace?.length && <details className="mb-1 text-xs text-forest/70" open={n === last}>
            <summary>{m.trace.length} tool call{m.trace.length > 1 ? 's' : ''}</summary>
            {m.trace.map((t, i) => <div key={i} className="flex gap-1 py-0.5">
              {t.ok === undefined ? <Loader2 size={12} className="animate-spin" /> : t.ok ? <Check size={12} className="text-leaf" /> : <X size={12} className="text-clay" />}
              <code className="break-all">{t.tool}({JSON.stringify(t.input, (_, v) => v === null || v === false ? undefined : v)}) {t.summary}</code>
            </div>)}
          </details>}
          {m.options ? <>
            <p>{m.content.split('\n')[0]}</p>
            <div className="mt-2 grid gap-2 sm:grid-cols-3">{m.options.map((d, i) => <button key={d.dish_id} disabled={busy || n !== last} onClick={() => send(String(i + 1))} className="card text-left text-sm disabled:opacity-60">
              <b>{i + 1}. {d.name}</b><div>{d.restaurant}</div><div>₹{d.price} + ₹{d.delivery_fee} delivery</div><div className="text-forest/70">{d.eta_minutes} min, spice {d.spice_level}/5</div>
            </button>)}</div>
          </> : <p className="whitespace-pre-wrap">{m.content || <Loader2 className="animate-spin" size={18} />}</p>}
          {m.preview && <div className="mt-2 rounded-2xl bg-mint p-3">
            <h3>Order preview</h3>
            {m.preview.items.map(i => <div key={i.dish_id} className="text-sm">{i.quantity} × {i.name}, {i.restaurant}: ₹{i.line_total}</div>)}
            <Summary cart={m.preview} />
            {n === last && <div className="mt-2 flex gap-2">
              <button className="btn bg-clay" disabled={busy} onClick={() => send('yes')}>{m.preview.confirmation_id ? 'Yes, place order' : 'Yes, approve amount'}</button>
              <button className="btn-soft" disabled={busy} onClick={() => send('no')}>Not now</button>
            </div>}
          </div>}
        </div>)}
        <div ref={end} />
      </div>
      {error && <p role="alert" className="mb-2 text-sm text-clay">{error}</p>}
      <form className="flex gap-2" onSubmit={e => { e.preventDefault(); send(text) }}>
        <input className="field" value={text} onChange={e => setText(e.target.value)} placeholder="Say what you feel like eating" aria-label="Message" />
        {Speech && <button type="button" className="btn-soft" aria-label="Speak your order" onClick={listen}><Mic size={18} /></button>}
        <button className="btn" disabled={busy}>Send</button>
      </form>
    </section>
    <CartPanel cart={cart} setCart={setCart} />
  </div>
}
