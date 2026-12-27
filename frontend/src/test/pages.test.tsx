import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../api', () => ({
  token: () => 'test-token',
  api: vi.fn(),
  sse: vi.fn(() => Promise.resolve())
}))

import { api, sse } from '../api'
import { Auth, Discover, GroupOrders, Orders } from '../pages'

const mockApi = vi.mocked(api)
const mockSse = vi.mocked(sse)

beforeEach(() => {
  mockApi.mockReset()
  mockSse.mockReset()
  mockSse.mockResolvedValue(undefined)
  localStorage.clear()
})
afterEach(() => vi.unstubAllGlobals())

describe('authentication and discovery', () => {
  it('logs in and stores the bearer token', async () => {
    mockApi.mockResolvedValueOnce({ token: 'new-token', user: {} })
    render(<MemoryRouter><Auth /></MemoryRouter>)
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'demo@example.com' } })
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'password123' } })
    fireEvent.click(screen.getByRole('button', { name: 'Log in' }))
    await waitFor(() => expect(localStorage.getItem('tg_token')).toBe('new-token'))
  })

  it('shows loading then discovery results', async () => {
    let resolveList!: (value: unknown) => void
    mockApi.mockReturnValueOnce(new Promise(resolve => { resolveList = resolve }))
    render(<MemoryRouter><Discover /></MemoryRouter>)
    expect(screen.getByRole('status')).toHaveTextContent('Loading restaurants')
    resolveList([{
      restaurant_id: 'R1', name: 'Safe Kitchen', cuisine: 'Healthy', rating: 4.5,
      eta_minutes: 25, distance_km: 2
    }])
    expect(await screen.findByText('Safe Kitchen')).toBeInTheDocument()
  })

  it('shows discovery errors', async () => {
    mockApi.mockRejectedValueOnce(new Error('Search unavailable'))
    render(<MemoryRouter><Discover /></MemoryRouter>)
    expect(await screen.findByRole('alert')).toHaveTextContent('Search unavailable')
  })

  it('shows loading and request errors for orders', async () => {
    let rejectOrders!: (reason: Error) => void
    mockApi.mockReturnValueOnce(new Promise((_, reject) => { rejectOrders = reject }))
    render(<MemoryRouter><Orders /></MemoryRouter>)
    expect(screen.getByRole('status')).toHaveTextContent('Loading your orders')
    rejectOrders(new Error('Orders unavailable'))
    expect(await screen.findByRole('alert')).toHaveTextContent('Orders unavailable')
  })

  it('updates order tracking status from server-sent events', async () => {
    mockApi.mockResolvedValueOnce([{
      order_id: 'ORD-1', status: 'PREPARING', total: 300, eta_minutes: 30,
      items: [{ name: 'Dosa', quantity: 1, restaurant: 'Kitchen' }]
    }])
    mockSse.mockImplementation(async (_path, onEvent) => {
      onEvent({
        order_id: 'ORD-1', status: 'OUT_FOR_DELIVERY', total: 300, eta_minutes: 30,
        items: [{ name: 'Dosa', quantity: 1, restaurant: 'Kitchen' }]
      })
    })

    render(<MemoryRouter><Orders /></MemoryRouter>)
    expect(await screen.findByText('out for delivery')).toBeInTheDocument()
  })

  it('enables opt-in foreground order alerts and reports SSE status changes', async () => {
    const shown = vi.fn()
    class MockNotification {
      static permission: NotificationPermission = 'default'
      static async requestPermission() {
        MockNotification.permission = 'granted'
        return 'granted' as NotificationPermission
      }
      constructor(title: string, options?: NotificationOptions) { shown(title, options) }
    }
    vi.stubGlobal('Notification', MockNotification)
    const orderList = [{
      order_id: 'ORD-1', status: 'PREPARING', total: 300, eta_minutes: 30,
      items: [{ name: 'Dosa', quantity: 1, restaurant: 'Kitchen' }]
    }]
    mockApi.mockResolvedValue(orderList)
    let updateStatus: (() => void) | undefined
    mockSse.mockImplementation(async (_path, onEvent) => {
      updateStatus = () => onEvent({
          order_id: 'ORD-1', status: 'OUT_FOR_DELIVERY', total: 300, eta_minutes: 30,
          items: [{ name: 'Dosa', quantity: 1, restaurant: 'Kitchen' }]
        })
    })
    render(<MemoryRouter><Orders /></MemoryRouter>)
    fireEvent.click(screen.getByRole('button', { name: 'Enable order alerts' }))
    await waitFor(() => expect(localStorage.getItem('tg_order_notifications')).toBe('true'))
    await waitFor(() => expect(updateStatus).toBeDefined())
    updateStatus?.()
    await waitFor(() => expect(shown).toHaveBeenCalledWith('Order ORD-1', { body: 'Status: out for delivery' }))
  })

  it('keeps order tracking available when desktop notifications are unsupported', async () => {
    vi.stubGlobal('Notification', undefined)
    mockApi.mockResolvedValueOnce([])
    render(<MemoryRouter><Orders /></MemoryRouter>)
    expect(await screen.findByText(/Desktop alerts are not supported/)).toBeInTheDocument()
  })
})

describe('shared group orders', () => {
  it('creates a group, adds an item, and transfers it to secure checkout', async () => {
    let itemAdded = false
    let transferred = false
    mockApi.mockImplementation(async (path, method = 'GET') => {
      if (path === '/api/restaurants') return [{
        name: 'Kitchen', matching_dishes: [{ dish_id: 'D1', name: 'Veg curry' }]
      }]
      if (path === '/api/group-carts' && method === 'POST')
        return { cart_id: 'group-1', invite_code: 'one-time-invite-code-value' }
      if (path === '/api/group-carts/group-1') return {
        cart_id: 'group-1', owner: true, status: transferred ? 'TRANSFERRED' : 'OPEN', member_count: 1,
        can_transfer: itemAdded && !transferred,
        items: itemAdded ? [{
          dish_id: 'D1', name: 'Veg curry', restaurant: 'Kitchen', quantity: 1, my_quantity: 1,
          contributors: 1, allergens: [], eligible_for_all: true
        }] : []
      }
      if (path === '/api/group-carts/group-1/items') { itemAdded = true; return {} }
      if (path === '/api/group-carts/group-1/transfer') { transferred = true; return {} }
      return {}
    })
    render(<MemoryRouter><GroupOrders /></MemoryRouter>)
    fireEvent.click(await screen.findByRole('button', { name: 'Create shared cart' }))
    expect(await screen.findByText('one-time-invite-code-value')).toBeInTheDocument()
    expect(await screen.findByText(/You own this cart/)).toBeInTheDocument()
    fireEvent.change(screen.getByRole('combobox', { name: 'Menu item' }), { target: { value: 'D1' } })
    fireEvent.click(screen.getByRole('button', { name: 'Add to group cart' }))
    expect(await screen.findByText(/Veg curry/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Transfer to my checkout cart' }))
    expect(await screen.findByRole('link', { name: 'Continue to secure checkout' })).toBeInTheDocument()
    expect(mockApi).toHaveBeenCalledWith('/api/group-carts/group-1/transfer', 'POST')
  })

  it('removes a participant from the server when they leave', async () => {
    localStorage.setItem('tg_group_cart_id', 'group-2')
    mockApi.mockResolvedValueOnce({
      cart_id: 'group-2', owner: false, status: 'OPEN', member_count: 2, can_transfer: false, items: []
    })
    mockApi.mockResolvedValueOnce([])
    mockApi.mockResolvedValueOnce({ cart_id: 'group-2', status: 'OPEN' })
    mockApi.mockResolvedValueOnce([])
    render(<MemoryRouter><GroupOrders /></MemoryRouter>)
    fireEvent.click(await screen.findByRole('button', { name: 'Leave shared cart' }))
    await waitFor(() => expect(mockApi).toHaveBeenCalledWith('/api/group-carts/group-2/members/me', 'DELETE'))
    expect(localStorage.getItem('tg_group_cart_id')).toBeNull()
  })
})

describe('order cancellation', () => {
  it('requires a preview confirmation before canceling', async () => {
    mockApi.mockResolvedValueOnce([{
      order_id: 'ORD-1', status: 'PLACED', total: 300, eta_minutes: 30,
      items: [{ name: 'Dosa', quantity: 1, restaurant: 'Kitchen' }]
    }])
    mockApi.mockResolvedValueOnce({ order_id: 'ORD-1', confirmation_id: 'cancel-1', status: 'CANCELLATION_CONFIRMATION_REQUIRED' })
    mockApi.mockResolvedValueOnce({ order_id: 'ORD-1', status: 'CANCELLED' })
    mockApi.mockResolvedValueOnce([{
      order_id: 'ORD-1', status: 'CANCELLED', total: 300, eta_minutes: 30,
      items: [{ name: 'Dosa', quantity: 1, restaurant: 'Kitchen' }]
    }])

    render(<MemoryRouter><Orders /></MemoryRouter>)
    await screen.findByText('ORD-1')
    fireEvent.click(screen.getByRole('button', { name: 'Cancel order' }))
    expect(await screen.findByText(/Confirm cancellation/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Yes, cancel' }))
    await waitFor(() => expect(mockApi).toHaveBeenCalledWith(
      '/api/orders/ORD-1/cancel', 'POST',
      expect.objectContaining({ confirmation_id: 'cancel-1', explicit_confirmation: true })
    ))
  })
})
