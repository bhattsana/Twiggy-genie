import ReactDOM from 'react-dom/client'
import { BrowserRouter, Navigate, NavLink, Route, Routes, useLocation } from 'react-router-dom'
import { token } from './api'
import Chat from './Chat'
import { Auth, Discover, GroupOrders, Landing, Menu, Orders, Profile } from './pages'
import './index.css'

function App() {
  useLocation() // re-render the header after login and logout
  const guard = (page: JSX.Element) => (token() ? page : <Navigate to="/login" />)
  return <div className="mx-auto max-w-6xl p-3 sm:p-6">
    <nav className="mb-5 flex flex-wrap items-center gap-4">
      <NavLink to="/" className="mr-auto font-display text-2xl font-extrabold">Twiggy Genie</NavLink>
      {token() && <>
        {[['/chat', 'Genie'], ['/discover', 'Restaurants'], ['/groups', 'Group order'],
          ['/orders', 'Orders'], ['/profile', 'Profile']].map(([to, label]) =>
          <NavLink key={to} to={to} className={({ isActive }) => isActive ? 'font-bold underline underline-offset-4' : ''}>{label}</NavLink>)}
        <button onClick={() => { localStorage.removeItem('tg_token'); location.assign('/') }}>Log out</button>
      </>}
    </nav>
    <Routes>
      <Route path="/" element={<Landing />} />
      <Route path="/signup" element={<Auth signup />} />
      <Route path="/login" element={<Auth />} />
      <Route path="/chat" element={guard(<Chat />)} />
      <Route path="/discover" element={guard(<Discover />)} />
      <Route path="/menu/:id" element={guard(<Menu />)} />
      <Route path="/orders" element={guard(<Orders />)} />
      <Route path="/groups" element={guard(<GroupOrders />)} />
      <Route path="/profile" element={guard(<Profile />)} />
      <Route path="*" element={<Navigate to="/" />} />
    </Routes>
  </div>
}

ReactDOM.createRoot(document.getElementById('root')!).render(<BrowserRouter><App /></BrowserRouter>)
