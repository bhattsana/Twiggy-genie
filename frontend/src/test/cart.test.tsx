import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

vi.mock('../api', () => ({
  token: () => 'test-token',
  api: vi.fn()
}))

import { api } from '../api'
import CartPanel from '../Cart'

const cart = {
  items: [{ dish_id: 'D1', name: 'Dosa', restaurant: 'Kitchen', quantity: 1,
    unit_price: 100, line_total: 100, allergens: [], spice_level: 2, veg_type: 'veg' }],
  subtotal: 100, delivery_fee: 20, total: 120, currency: 'INR', eta_minutes: 30,
  problems: [], over_budget: false, budget: 500, deliver_to: 'City'
}

describe('cart checkout', () => {
  it('shows cart loading state instead of an empty-cart message', () => {
    render(<CartPanel cart={null} setCart={vi.fn()} />)
    expect(screen.getByRole('status')).toHaveTextContent('Loading your cart')
    expect(screen.queryByText(/Empty\./)).not.toBeInTheDocument()
  })

  it('places only after an explicit confirmation field is sent', async () => {
    const mockApi = vi.mocked(api)
    mockApi.mockReset()
    mockApi.mockResolvedValueOnce({
      ...cart, status: 'AWAITING_USER_CONFIRMATION',
      confirmation_id: 'preview-1', message: 'Confirm'
    })
    mockApi.mockResolvedValueOnce({ order_id: 'ORD-1' })
    mockApi.mockResolvedValueOnce(cart)

    render(<CartPanel cart={cart} setCart={vi.fn()} />)
    fireEvent.click(screen.getByRole('button', { name: 'Review order' }))
    await screen.findByText('Order preview')
    fireEvent.click(screen.getByRole('button', { name: 'Place order for ₹120' }))

    await waitFor(() => expect(mockApi).toHaveBeenCalledWith(
      '/api/orders/place', 'POST',
      { confirmation_id: 'preview-1', explicit_confirmation: true }
    ))
  })

  it('shows cart mutation errors', async () => {
    const mockApi = vi.mocked(api)
    mockApi.mockReset()
    mockApi.mockRejectedValueOnce(new Error('Dish is no longer available'))
    render(<CartPanel cart={cart} setCart={vi.fn()} />)
    fireEvent.click(screen.getByRole('button', { name: 'Fewer Dosa' }))
    expect(await screen.findByRole('status')).toHaveTextContent('Dish is no longer available')
  })
})
