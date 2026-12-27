import { Minus, Plus, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { api, type Cart, type Preview } from './api'

export function Summary({ cart }: { cart: Cart }) {
  return <dl className="mt-3 space-y-1 border-t border-forest/10 pt-3 text-sm">
    <div className="flex justify-between"><dt>Subtotal</dt><dd>₹{cart.subtotal}</dd></div>
    <div className="flex justify-between"><dt>Delivery fee</dt><dd>₹{cart.delivery_fee}</dd></div>
    <div className="flex justify-between text-base font-bold"><dt>Total</dt><dd>₹{cart.total}</dd></div>
    <div className="text-forest/70">About {cart.eta_minutes} min to {cart.deliver_to}</div>
    {cart.over_budget && <div className="text-clay">Above your usual budget of ₹{cart.budget}</div>}
    {cart.problems.map(p => <div key={p} className="text-clay">{p}</div>)}
  </dl>
}

export default function CartPanel({ cart, setCart }: { cart: Cart | null; setCart: (c: Cart) => void }) {
  const [preview, setPreview] = useState<Preview | null>(null)
  const [note, setNote] = useState('')
  const act = async (fn: () => Promise<void>) => { setNote(''); try { await fn() } catch (e) { setNote((e as Error).message) } }
  const change = (dish_id: string, quantity: number) => act(async () => {
    setPreview(null)
    setCart(await api<Cart>('/api/cart/items', 'POST', { dish_id, quantity, mode: 'set' }))
  })
  const review = (confirm_large = false) => act(async () => setPreview(await api<Preview>('/api/orders/preview', 'POST', { confirm_large })))
  const place = () => act(async () => {
    const order = await api<{ order_id: string }>('/api/orders/place', 'POST', {
      confirmation_id: preview!.confirmation_id,
      explicit_confirmation: true
    })
    setPreview(null); setNote(`Order ${order.order_id} placed. Track it under Orders.`); setCart(await api<Cart>('/api/cart'))
  })
  return <aside id="cart" className="card h-fit" aria-label="Your cart">
    <h2 className="text-xl">Your cart</h2>
    {cart === null ? <p role="status" className="mt-2 text-sm text-forest/70">Loading your cart…</p>
      : !cart.items.length ? <p className="mt-2 text-sm text-forest/70">Empty. Ask Genie for something, or add from a menu.</p> : <>
      {cart.items.map(i => <div key={i.dish_id} className="mt-3 text-sm">
        <div className="flex justify-between gap-2 font-bold"><span>{i.name}</span><span>₹{i.line_total}</span></div>
        <div className="text-forest/70">{i.restaurant}, ₹{i.unit_price} each</div>
        <div className="mt-1 flex items-center gap-2">
          <button className="btn-soft" aria-label={`Fewer ${i.name}`} onClick={() => change(i.dish_id, i.quantity - 1)}><Minus size={14} /></button>
          <span>{i.quantity}</span>
          <button className="btn-soft" aria-label={`More ${i.name}`} onClick={() => change(i.dish_id, i.quantity + 1)}><Plus size={14} /></button>
          <button className="ml-auto" aria-label={`Remove ${i.name}`} onClick={() => change(i.dish_id, 0)}><Trash2 size={16} /></button>
        </div>
      </div>)}
      <Summary cart={cart} />
      {!preview && <button className="btn mt-3 w-full" onClick={() => review()}>Review order</button>}
    </>}
    {preview && <div className="mt-3 rounded-xl bg-mint p-3 text-sm">
      <h3 className="text-base">Order preview</h3>
      {preview.items.map(i => <div key={i.dish_id}>{i.quantity} × {i.name}</div>)}
      <Summary cart={preview} />
      {preview.confirmation_id
        ? <button className="btn mt-2 w-full bg-clay" onClick={place}>Place order for ₹{preview.total}</button>
        : <button className="btn mt-2 w-full bg-clay" onClick={() => review(true)}>I approve ₹{preview.total}, above ₹2,000</button>}
      <button className="btn-soft mt-2 w-full" onClick={() => setPreview(null)}>Go back</button>
    </div>}
    {note && <p role="status" className="mt-2 text-sm text-clay">{note}</p>}
  </aside>
}
