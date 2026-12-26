import { useEffect, useState, type FormEvent } from 'react'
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
    {error && <p className="text-clay">{error}</p>}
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
  useEffect(() => {
    const stop = new AbortController()
    api<Order[]>('/api/orders').then(list => {
      setOrders(list)
      list.filter(o => !['DELIVERED', 'CANCELLED'].includes(o.status)).forEach(o =>
        sse(`/api/orders/${o.order_id}/events`, next => setOrders(all => all!.map(x => x.order_id === next.order_id ? next : x)), undefined, stop.signal).catch(() => {}))
    }).catch(e => setError(e.message))
    return () => stop.abort()
  }, [round])
  return <>
    <h1 className="text-3xl">Your orders</h1>
    {error && <p className="text-clay">{error}</p>}
    {orders?.length === 0 && <p>No orders yet. <Link className="underline" to="/chat">Ask Genie for something</Link>.</p>}
    <div className="mt-3 space-y-3">{orders?.map(o => <article key={o.order_id} className="card">
      <div className="flex flex-wrap justify-between gap-2"><b>{o.order_id}</b><span className="rounded-full bg-mint px-3 text-sm">{o.status.replace(/_/g, ' ').toLowerCase()}</span></div>
      {o.items.map(i => <div key={i.name} className="text-sm">{i.quantity} × {i.name}, {i.restaurant}</div>)}
      <div className="text-sm">₹{o.total}, estimated {o.eta_minutes} min at order time</div>
      {['PLACED', 'ACCEPTED', 'PREPARING'].includes(o.status) && <button className="btn-soft mt-2" onClick={() => api(`/api/orders/${o.order_id}/cancel`, 'POST').then(() => setRound(r => r + 1)).catch(e => setError(e.message))}>Cancel order</button>}
    </article>)}</div>
  </>
}
