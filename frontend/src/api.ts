export const BASE: string = (import.meta as any).env.VITE_API_URL ?? ''
export const token = () => localStorage.getItem('tg_token')

export type Line = { dish_id: string; name: string; restaurant: string; quantity: number; unit_price: number; line_total: number }
export type Cart = { items: Line[]; subtotal: number; delivery_fee: number; total: number; eta_minutes: number; problems: string[]; over_budget: boolean; budget: number; deliver_to: string }
export type Preview = Cart & { status: string; confirmation_id: string | null; message: string }
export type Dish = { dish_id: string; name: string; restaurant: string; price: number; delivery_fee: number; eta_minutes: number; spice_level: number; veg_type: string; allergens: string[]; rating: number }
export type Order = { order_id: string; status: string; total: number; eta_minutes: number; items: { name: string; quantity: number; restaurant: string }[] }

async function request(path: string, init: RequestInit = {}) {
  const res = await fetch(BASE + path, { ...init, headers: { 'Content-Type': 'application/json', ...(token() ? { Authorization: `Bearer ${token()}` } : {}) } })
  if (res.status === 401 && token()) { localStorage.removeItem('tg_token'); location.assign('/login') }
  if (!res.ok) {
    const body = await res.json().catch(() => ({}))
    throw new Error(typeof body.detail === 'string' ? body.detail : body.detail?.[0]?.msg ?? `Request failed (${res.status})`)
  }
  return res
}
export const api = async <T,>(path: string, method = 'GET', body?: unknown): Promise<T> =>
  (await request(path, { method, body: body === undefined ? undefined : JSON.stringify(body) })).json()

/** Reads a server-sent event stream with fetch so the bearer token stays in a header, not the URL. */
export async function sse(path: string, onEvent: (e: any) => void, body?: unknown, signal?: AbortSignal) {
  const res = await request(path, body ? { method: 'POST', body: JSON.stringify(body), signal } : { signal })
  const reader = res.body!.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) return
    buffer += decoder.decode(value, { stream: true })
    const parts = buffer.split('\n\n')
    buffer = parts.pop()!
    parts.filter(p => p.startsWith('data: ')).forEach(p => onEvent(JSON.parse(p.slice(6))))
  }
}
