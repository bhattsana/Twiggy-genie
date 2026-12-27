import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, sse, token, type Cart, type Dish, type Order } from './api'
import CartPanel from './Cart'

const CITIES = ['Bengaluru', 'Mumbai', 'Delhi', 'Hyderabad', 'Chennai', 'Pune']
const ALLERGENS = ['dairy', 'gluten', 'soy', 'peanut', 'tree_nut', 'egg', 'shellfish']

export function Landing() {
  return <section className="py-10 sm:py-20">
    <h1 className="max-w-3xl text-5xl font-extrabold leading-tight sm:text-7xl">Tell Genie what you can eat. It remembers.</h1>
    <p className="mt-5 max-w-xl text-lg">Order in plain English or Hinglish across six cities. Dishes with your allergens are blocked, and nothing is ordered until you say yes.</p>
    <div className="mt-8 flex gap-3"><Link className="btn" to={token() ? '/chat' : '/signup'}>Start ordering</Link>{!token() && <Link className="btn-soft" to="/login">Log in</Link>}</div>
  </section>
}

function ProfileFields({ value }: { value: any }) {
  return <>
    <label className="block">City<select name="city" className="field" defaultValue={value.city}>{CITIES.map(c => <option key={c}>{c}</option>)}</select></label>
    <label className="block">Delivery address<input name="address" className="field" defaultValue={value.address} /></label>
    <label className="block">Diet<select name="diet" className="field" defaultValue={value.diet}>
      <option value="veg">Vegetarian</option><option value="nonveg">Non-vegetarian</option><option value="eggetarian">Eggetarian</option><option value="jain">Jain</option></select></label>
    <fieldset><legend>Allergies</legend>{ALLERGENS.map(a => <label key={a} className="mr-3 inline-block"><input type="checkbox" name="allergens" value={a} defaultChecked={value.allergens?.includes(a)} /> {a.replace('_', ' ')}</label>)}</fieldset>
    <label className="block">Usual budget (₹)<input name="budget" type="number" min={1} className="field" defaultValue={value.budget} /></label>
  </>
}
const readProfile = (f: FormData) => ({ city: f.get('city'), address: f.get('address'), diet: f.get('diet'), allergens: f.getAll('allergens'), budget: Number(f.get('budget')) })

export function Auth({ signup }: { signup?: boolean }) {
  const go = useNavigate()
  const [error, setError] = useState('')
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const f = new FormData(e.currentTarget)
    const body = { email: f.get('email'), password: f.get('password'), ...(signup ? readProfile(f) : {}) }
    try {
      const res = await api<{ token: string }>(`/api/auth/${signup ? 'signup' : 'login'}`, 'POST', body)
      localStorage.setItem('tg_token', res.token); go('/chat')
    } catch (err) { setError((err as Error).message) }
  }
  return <form key={String(signup)} onSubmit={submit} className="card mx-auto max-w-md space-y-3">
    <h1 className="text-3xl">{signup ? 'Create your account' : 'Log in'}</h1>
    <label className="block">Email<input name="email" type="email" required className="field" /></label>
    <label className="block">Password<input name="password" type="password" required minLength={8} className="field" /></label>
    {signup && <ProfileFields value={{ city: 'Bengaluru', diet: 'veg', budget: 500 }} />}
    {error && <p role="alert" className="text-clay">{error}</p>}
    <button className="btn w-full">{signup ? 'Create account' : 'Log in'}</button>
    <Link className="block text-center underline" to={signup ? '/login' : '/signup'}>{signup ? 'I already have an account' : 'Create an account'}</Link>
  </form>
}

export function Profile() {
  const [data, setData] = useState<any>(null)
  const [note, setNote] = useState('')
  useEffect(() => { api('/api/profile').then(setData).catch(e => setNote(e.message)) }, [])
  if (!data) return <p>{note || 'Loading your profile…'}</p>
  return <form className="card mx-auto max-w-md space-y-3" onSubmit={async e => {
    e.preventDefault()
    try { setData(await api('/api/profile', 'PUT', readProfile(new FormData(e.currentTarget)))); setNote('Saved') } catch (err) { setNote((err as Error).message) }
  }}>
    <h1 className="text-3xl">Profile and preferences</h1>
    <p className="text-sm">{data.email}</p>
    <ProfileFields value={data} />
    <button className="btn">Save profile</button> <span role="status">{note}</span>
  </form>
}

export function Discover() {
  const [list, setList] = useState<any[] | null>(null)
  const [error, setError] = useState('')
  const load = (q = '') => api<any[]>(`/api/restaurants?${q}`).then(setList).catch(e => setError(e.message))
  useEffect(() => { load() }, [])
  return <>
    <h1 className="text-3xl">Restaurants for you</h1>
    <form className="my-4 grid gap-2 sm:grid-cols-6" onSubmit={e => {
      e.preventDefault()
      const q = new URLSearchParams()
      new FormData(e.currentTarget).forEach((v, k) => v && q.set(k, String(v)))
      load(q.toString())
    }}>
      <input className="field sm:col-span-2" name="dish_query" placeholder="Dish" aria-label="Dish" />
      <select className="field" name="cuisine" aria-label="Cuisine"><option value="">Any cuisine</option>{['South Indian', 'North Indian', 'Chinese', 'Biryani', 'Street Food', 'Healthy', 'Desserts', 'Seafood'].map(c => <option key={c}>{c}</option>)}</select>
      <input className="field" name="max_price" type="number" placeholder="Max ₹" aria-label="Maximum price" />
      <input className="field" name="max_eta_minutes" type="number" placeholder="Max min" aria-label="Maximum delivery minutes" />
      <select className="field" name="min_rating" aria-label="Minimum rating"><option value="">Any rating</option><option value="4">4+</option><option value="4.5">4.5+</option></select>
      <label><input type="checkbox" name="veg_only" value="true" /> Veg only</label>
      <button className="btn sm:col-start-6">Search</button>
    </form>
    {error && <p role="alert" className="text-clay">{error}</p>}
    {list === null && !error && <p role="status">Loading restaurants…</p>}
    {list?.length === 0 && <p>No open restaurant matches. Try removing a filter.</p>}
    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">{list?.map(r => <Link key={r.restaurant_id} to={`/menu/${r.restaurant_id}`} className="card">
      <h2 className="text-lg">{r.name}</h2><p className="text-sm">{r.cuisine}, rated {r.rating}</p><p className="text-sm text-forest/70">from {r.eta_minutes} min, {r.distance_km} km</p>
    </Link>)}</div>
  </>
}

export function Menu() {
  const { id } = useParams()
  const [menu, setMenu] = useState<any>(null)
  const [cart, setCart] = useState<Cart | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    api(`/api/restaurants/${id}/menu`).then(setMenu).catch(e => setError(e.message))
    api<Cart>('/api/cart').then(setCart).catch(e => setError(e.message))
  }, [id])
  return <div className="grid gap-4 lg:grid-cols-[1fr_320px]">
    <section>
      {menu && <><h1 className="text-3xl">{menu.name}</h1><p>{menu.is_open ? `${menu.cuisine} in ${menu.city}` : 'Closed right now'}</p>
        {menu.hidden_by_profile > 0 && <p className="text-sm text-forest/70">{menu.hidden_by_profile} dishes hidden by your diet and allergies.</p>}</>}
      {error && <p role="alert" className="text-clay">{error}</p>}
      <div className="mt-3 grid gap-2 sm:grid-cols-2">{menu?.dishes.map((d: Dish) => <div key={d.dish_id} className="card text-sm">
        <b>{d.name}</b><div>₹{d.price}, spice {d.spice_level}/5, rated {d.rating}</div>
        <div className="text-forest/70">{d.allergens.length ? `Contains ${d.allergens.join(', ')}` : 'No listed allergens'}</div>
        <button className="btn-soft mt-2" disabled={!menu.is_open} onClick={() => { setError(''); api<Cart>('/api/cart/items', 'POST', { dish_id: d.dish_id }).then(setCart).catch(e => setError(e.message)) }}>Add</button>
      </div>)}</div>
    </section>
    <CartPanel cart={cart} setCart={setCart} />
    {!!cart?.items.length && <a href="#cart" className="btn fixed inset-x-3 bottom-3 text-center lg:hidden">View cart, ₹{cart.total}</a>}
  </div>
}

export function Orders() {
  const [orders, setOrders] = useState<Order[] | null>(null)
  const [error, setError] = useState('')
  const [round, setRound] = useState(0)
  const [notifications, setNotifications] = useState(() =>
    typeof Notification !== 'undefined' && Notification.permission === 'granted' &&
    localStorage.getItem('tg_order_notifications') === 'true')
  const [cancelPreview, setCancelPreview] = useState<{ order_id: string; confirmation_id: string } | null>(null)
  const knownStatuses = useRef(new Map<string, string>())
  useEffect(() => {
    const stop = new AbortController()
    api<Order[]>('/api/orders').then(list => {
      setOrders(list)
      list.forEach(order => knownStatuses.current.set(order.order_id, order.status))
      list.filter(o => !['DELIVERED', 'CANCELLED'].includes(o.status)).forEach(o =>
        sse(`/api/orders/${o.order_id}/events`, next => {
          const previous = knownStatuses.current.get(next.order_id)
          knownStatuses.current.set(next.order_id, next.status)
          setOrders(all => all!.map(x => x.order_id === next.order_id ? next : x))
          if (previous && previous !== next.status && notifications && typeof Notification !== 'undefined') {
            try {
              if (Notification.permission === 'granted') {
                new Notification(`Order ${next.order_id}`, { body: `Status: ${next.status.replace(/_/g, ' ').toLowerCase()}` })
              } else {
                setError('Desktop alert permission is unavailable; order tracking remains visible on this page.')
              }
            } catch (e) {
              setError(`Could not show the order alert: ${(e as Error).message}`)
            }
          }
        }, undefined, stop.signal).catch(e => {
          if (!stop.signal.aborted) setError(`Live order updates are unavailable: ${(e as Error).message}`)
        }))
    }).catch(e => setError(e.message))
    return () => stop.abort()
  }, [round, notifications])
  async function enableNotifications() {
    if (typeof Notification === 'undefined') {
      setError('Desktop notifications are not supported by this browser.')
      return
    }
    if (Notification.permission === 'denied') {
      setError('Desktop notifications are blocked in browser settings.')
      return
    }
    try {
      const permission = await Notification.requestPermission()
      if (permission === 'granted') {
        localStorage.setItem('tg_order_notifications', 'true')
        setNotifications(true)
        setError('')
      } else {
        setError('Notification permission was not granted. Order tracking remains available on this page.')
      }
    } catch (e) {
      setError(`Could not request notification permission: ${(e as Error).message}`)
    }
  }
  return <>
    <h1 className="text-3xl">Your orders</h1>
    {typeof Notification !== 'undefined' && !notifications && <div className="my-2">
      <button className="btn-soft" onClick={() => { void enableNotifications() }}>Enable order alerts</button>
      <p className="text-xs text-forest/70">Alerts work only while this page is open; this is not background push.</p>
    </div>}
    {typeof Notification === 'undefined' && <p className="text-xs text-forest/70">
      Desktop alerts are not supported by this browser; order tracking remains available while this page is open.
    </p>}
    {error && <p role="alert" className="text-clay">{error}</p>}
    {orders === null && !error && <p role="status">Loading your orders…</p>}
    {orders?.length === 0 && <p>No orders yet. <Link className="underline" to="/chat">Ask Genie for something</Link>.</p>}
    <div className="mt-3 space-y-3">{orders?.map(o => <article key={o.order_id} className="card">
      <div className="flex flex-wrap justify-between gap-2"><b>{o.order_id}</b><span className="rounded-full bg-mint px-3 text-sm">{o.status.replace(/_/g, ' ').toLowerCase()}</span></div>
      {o.items.map(i => <div key={i.name} className="text-sm">{i.quantity} × {i.name}, {i.restaurant}</div>)}
      <div className="text-sm">₹{o.total}, estimated {o.eta_minutes} min at order time</div>
      {['PLACED', 'ACCEPTED', 'PREPARING'].includes(o.status) && cancelPreview?.order_id !== o.order_id &&
        <button className="btn-soft mt-2" onClick={() => {
          api<{ order_id: string; confirmation_id: string }>(`/api/orders/${o.order_id}/cancel/preview`, 'POST')
            .then(setCancelPreview).catch(e => setError(e.message))
        }}>Cancel order</button>}
      {cancelPreview?.order_id === o.order_id && <div className="mt-2 rounded-xl bg-mint p-2 text-sm">
        <p>Confirm cancellation of <b>{o.order_id}</b>?</p>
        <button className="btn-soft mr-2" onClick={() => {
          api(`/api/orders/${o.order_id}/cancel`, 'POST', {
            confirmation_id: cancelPreview.confirmation_id,
            explicit_confirmation: true
          }).then(() => { setCancelPreview(null); setRound(r => r + 1) }).catch(e => setError(e.message))
        }}>Yes, cancel</button>
        <button className="btn-soft" onClick={() => setCancelPreview(null)}>No</button>
      </div>}
    </article>)}</div>
  </>
}

type SharedCartView = {
  cart_id: string
  owner: boolean
  status: string
  member_count: number
  can_transfer: boolean
  items: { dish_id: string; name: string; restaurant: string; quantity: number; my_quantity: number;
    contributors: number; allergens: string[]; eligible_for_all: boolean }[]
}

export function GroupOrders() {
  const [cartId, setCartId] = useState(() => localStorage.getItem('tg_group_cart_id') ?? '')
  const [group, setGroup] = useState<SharedCartView | null>(null)
  const [inviteCode, setInviteCode] = useState('')
  const [joinCode, setJoinCode] = useState('')
  const [dishId, setDishId] = useState('')
  const [quantity, setQuantity] = useState(1)
  const [dishes, setDishes] = useState<{ dish_id: string; name: string; restaurant: string }[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [note, setNote] = useState('')

  async function refresh(id = cartId) {
    if (!id) return
    setGroup(await api<SharedCartView>(`/api/group-carts/${encodeURIComponent(id)}`))
  }
  useEffect(() => {
    if (cartId) refresh().catch(e => setError(e.message))
    api<any[]>('/api/restaurants').then(restaurants => setDishes(
      restaurants.flatMap(r => (r.matching_dishes ?? []).map((dish: { dish_id: string; name: string }) =>
        ({ dish_id: dish.dish_id, name: dish.name, restaurant: r.name })))
    )).catch(e => setError(e.message))
  }, [cartId])

  async function createCart() {
    setBusy(true); setError(''); setNote('')
    try {
      const created = await api<{ cart_id: string; invite_code: string }>('/api/group-carts', 'POST')
      localStorage.setItem('tg_group_cart_id', created.cart_id)
      setInviteCode(created.invite_code)
      setCartId(created.cart_id)
      setNote('Shared cart created. Share the invite code with participants.')
    } catch (e) { setError((e as Error).message) } finally { setBusy(false) }
  }

  async function joinCart(e: FormEvent<HTMLFormElement>) {
    e.preventDefault(); setBusy(true); setError(''); setNote('')
    try {
      const joined = await api<{ cart_id: string }>('/api/group-carts/join', 'POST', { invite_code: joinCode })
      localStorage.setItem('tg_group_cart_id', joined.cart_id)
      setCartId(joined.cart_id); setJoinCode(''); setNote('Joined shared cart.')
    } catch (err) { setError((err as Error).message) } finally { setBusy(false) }
  }

  async function updateItem(id: string, amount: number, mode: 'add' | 'set' = 'add') {
    setBusy(true); setError(''); setNote('')
    try {
      await api(`/api/group-carts/${encodeURIComponent(cartId)}/items`, 'POST',
        { dish_id: id, quantity: amount, mode })
      await refresh()
    } catch (e) { setError((e as Error).message) } finally { setBusy(false) }
  }

  async function transfer() {
    setBusy(true); setError(''); setNote('')
    try {
      await api(`/api/group-carts/${encodeURIComponent(cartId)}/transfer`, 'POST')
      await refresh()
      setNote('Items moved to your personal cart. Continue to Genie for the normal preview and explicit order confirmation.')
    } catch (e) { setError((e as Error).message) } finally { setBusy(false) }
  }

  async function leaveGroup() {
    setBusy(true); setError('')
    try {
      if (group && !group.owner) {
        await api(`/api/group-carts/${encodeURIComponent(cartId)}/members/me`, 'DELETE')
      } else {
        setNote('The shared cart remains open for its participants.')
      }
      localStorage.removeItem('tg_group_cart_id')
      setCartId(''); setGroup(null); setInviteCode('')
    } catch (e) { setError((e as Error).message) } finally { setBusy(false) }
  }

  return <section className="mx-auto max-w-2xl space-y-4">
    <h1 className="text-3xl">Group order</h1>
    <p>Contribute to one shared cart. The owner transfers it to their personal cart, then checks out through the existing preview and explicit-confirmation flow.</p>
    {error && <p role="alert" className="text-clay">{error}</p>}
    {note && <p role="status">{note}</p>}
    {inviteCode && <div className="card break-all"><b>Share this invite code</b><p>{inviteCode}</p></div>}
    {!cartId && <div className="flex flex-wrap gap-3">
      <button className="btn" disabled={busy} onClick={() => { void createCart() }}>Create shared cart</button>
      <form className="flex gap-2" onSubmit={joinCart}>
        <input className="field" aria-label="Shared cart invite code" value={joinCode}
          onChange={e => setJoinCode(e.target.value)} placeholder="Invite code" required />
        <button className="btn-soft" disabled={busy}>Join</button>
      </form>
    </div>}
    {cartId && group && <>
      <div className="card">
        <p>{group.owner ? 'You own this cart' : 'You are a participant'} · {group.member_count} members · {group.status.toLowerCase()}</p>
        {group.items.length === 0 && <p>No contributions yet.</p>}
        <div className="mt-2 space-y-2">{group.items.map(item => <div key={item.dish_id} className="flex flex-wrap items-center justify-between gap-2">
          <span>{item.quantity} × {item.name} ({item.restaurant}) · {item.contributors} contributors</span>
          <span className={item.eligible_for_all ? 'text-forest' : 'text-clay'}>
            {item.eligible_for_all ? 'Fits all profiles' : 'Blocked by a participant restriction'}
          </span>
          {item.my_quantity > 0 && <button className="btn-soft" disabled={busy}
            onClick={() => { void updateItem(item.dish_id, 0, 'set') }}>Remove my contribution</button>}
        </div>)}</div>
      </div>
      {group.status === 'OPEN' && <form className="card flex flex-wrap gap-2" onSubmit={e => {
        e.preventDefault(); if (dishId) void updateItem(dishId, quantity)
      }}>
        <label className="min-w-56 flex-1">Menu item<select className="field" aria-label="Menu item" value={dishId}
          onChange={e => setDishId(e.target.value)} required>
          <option value="">Choose a dish</option>{dishes.map(d => <option key={d.dish_id} value={d.dish_id}>{d.name} — {d.restaurant}</option>)}
        </select></label>
        <label>Quantity<input className="field w-24" type="number" min={1} max={50} value={quantity}
          onChange={e => setQuantity(Number(e.target.value))} /></label>
        <button className="btn self-end" disabled={busy || !dishId}>Add to group cart</button>
      </form>}
      {group.owner && group.status === 'OPEN' && <button className="btn" disabled={busy || !group.can_transfer}
        onClick={() => { void transfer() }}>Transfer to my checkout cart</button>}
      {group.status === 'TRANSFERRED' && <Link className="btn" to="/chat">Continue to secure checkout</Link>}
      <button className="btn-soft block" disabled={busy} onClick={() => { void leaveGroup() }}>
        {group.owner ? 'Hide this shared cart' : 'Leave shared cart'}
      </button>
    </>}
    {cartId && !group && !error && <p role="status">Loading shared cart…</p>}
  </section>
}
