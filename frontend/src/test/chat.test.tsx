import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../api', () => ({
  api: vi.fn(),
  sse: vi.fn()
}))

import { api, sse } from '../api'
import Chat from '../Chat'

const mockApi = vi.mocked(api)
const mockSse = vi.mocked(sse)

const cart = {
  items: [], subtotal: 0, delivery_fee: 0, total: 0, currency: 'INR',
  eta_minutes: 0, problems: [], over_budget: false, budget: 500, deliver_to: 'City'
}

class FakeRecognition {
  lang = ''
  onresult: ((event: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null = null
  onerror: ((event: { error: string }) => void) | null = null
  onstart: (() => void) | null = null
  onend: (() => void) | null = null
  start() { this.onstart?.() }
  abort() { this.onend?.() }
}

class FakeUtterance {
  onerror: (() => void) | null = null
  constructor(readonly text: string) {}
}

function stubRecognition(value: typeof FakeRecognition | undefined) {
  Object.defineProperty(window, 'SpeechRecognition', { configurable: true, value })
  Object.defineProperty(window, 'webkitSpeechRecognition', { configurable: true, value: undefined })
}

function stubWebkitRecognition(value: typeof FakeRecognition) {
  Object.defineProperty(window, 'SpeechRecognition', { configurable: true, value: undefined })
  Object.defineProperty(window, 'webkitSpeechRecognition', { configurable: true, value })
}

function stubMicrophonePermission(state: PermissionState) {
  const permissionStatus = {
    state,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn()
  }
  const query = vi.fn().mockResolvedValue(permissionStatus)
  Object.defineProperty(navigator, 'permissions', { configurable: true, value: { query } })
  return query
}

function stubReadAloud() {
  const speechSynthesis = { cancel: vi.fn(), speak: vi.fn() }
  Object.defineProperty(window, 'speechSynthesis', { configurable: true, value: speechSynthesis })
  Object.defineProperty(globalThis, 'SpeechSynthesisUtterance', { configurable: true, value: FakeUtterance })
  return speechSynthesis
}

beforeEach(() => {
  mockApi.mockReset()
  mockApi.mockResolvedValueOnce([]).mockResolvedValueOnce(cart).mockResolvedValue(cart)
  mockSse.mockReset()
  mockSse.mockResolvedValue(undefined)
  stubRecognition(undefined)
  Object.defineProperty(navigator, 'permissions', { configurable: true, value: undefined })
  Object.defineProperty(window, 'isSecureContext', { configurable: true, value: true })
  Object.defineProperty(window, 'speechSynthesis', { configurable: true, value: undefined })
  Object.defineProperty(globalThis, 'SpeechSynthesisUtterance', { configurable: true, value: undefined })
})

describe('voice support', () => {
  it('offers typing fallbacks when browser voice APIs are unavailable', async () => {
    render(<Chat />)
    expect(await screen.findByText(/Voice input is unavailable; type your request/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Speak your order' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Read replies aloud' })).toBeDisabled()
    expect(screen.getByText(/Read-aloud is unavailable/)).toBeInTheDocument()
  })

  it('requires a secure context for browser speech recognition', async () => {
    Object.defineProperty(window, 'isSecureContext', { configurable: true, value: false })
    stubRecognition(FakeRecognition)
    render(<Chat />)
    expect(await screen.findByText(/Voice input requires HTTPS or localhost/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Speak your order' })).toBeDisabled()
    expect(screen.getByLabelText('Message')).toBeEnabled()
  })

  it('places recognized speech in the input for review, without sending it', async () => {
    let recognition: FakeRecognition | undefined
    class TestRecognition extends FakeRecognition {
      constructor() {
        super()
        recognition = this
      }
    }
    stubRecognition(TestRecognition)
    render(<Chat />)
    fireEvent.click(await screen.findByRole('button', { name: 'Speak your order' }))
    expect(recognition?.lang).toBe('en-IN')
    act(() => recognition?.onresult?.({ results: [[{ transcript: 'vegetarian dinner under 350' }]] }))
    await waitFor(() => expect(screen.getByLabelText('Message')).toHaveValue('vegetarian dinner under 350'))
    expect(mockSse).not.toHaveBeenCalled()
  })

  it('supports prefixed recognition and announces active listening', async () => {
    let recognition: FakeRecognition | undefined
    class WebkitRecognition extends FakeRecognition {
      constructor() {
        super()
        recognition = this
      }
    }
    stubWebkitRecognition(WebkitRecognition)
    render(<Chat />)
    fireEvent.click(await screen.findByRole('button', { name: 'Speak your order' }))
    expect(await screen.findByRole('status')).toHaveTextContent(/Listening… Speak now/)
    const stopButton = screen.getByRole('button', { name: 'Stop listening' })
    expect(stopButton).toHaveAttribute('aria-pressed', 'true')
    fireEvent.click(stopButton)
    await waitFor(() => expect(screen.queryByText(/Listening… Speak now/)).not.toBeInTheDocument())
    expect(screen.getByLabelText('Message')).toBeEnabled()
    expect(recognition).toBeDefined()
  })

  it('uses the selected Hindi recognition language for Hindi and Hinglish speech', async () => {
    let recognition: FakeRecognition | undefined
    class TestRecognition extends FakeRecognition {
      constructor() {
        super()
        recognition = this
      }
    }
    stubRecognition(TestRecognition)
    render(<Chat />)
    fireEvent.change(await screen.findByRole('combobox', { name: 'Voice input language' }),
      { target: { value: 'hi-IN' } })
    fireEvent.click(screen.getByRole('button', { name: 'Speak your order' }))
    expect(recognition?.lang).toBe('hi-IN')
    expect(screen.getByLabelText('Message')).toBeEnabled()
  })

  it('detects a blocked microphone permission before starting recognition', async () => {
    const query = stubMicrophonePermission('denied')
    const start = vi.fn()
    class TestRecognition extends FakeRecognition {
      start() { start() }
    }
    stubRecognition(TestRecognition)
    render(<Chat />)
    expect(await screen.findByText(/Microphone permission is blocked for this site/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Speak your order' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(/Allow it in browser settings/)
    expect(query).toHaveBeenCalledWith({ name: 'microphone' })
    expect(start).not.toHaveBeenCalled()
    expect(screen.getByLabelText('Message')).toBeEnabled()
  })

  it('explains denied microphone permission and keeps text input available', async () => {
    let recognition: FakeRecognition | undefined
    class TestRecognition extends FakeRecognition {
      constructor() {
        super()
        recognition = this
      }
    }
    stubRecognition(TestRecognition)
    render(<Chat />)
    fireEvent.click(await screen.findByRole('button', { name: 'Speak your order' }))
    act(() => recognition?.onerror?.({ error: 'not-allowed' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(/Microphone access was denied/)
    expect(screen.getByLabelText('Message')).toBeEnabled()
  })

  it('distinguishes recognition-service network failures from permission errors', async () => {
    let recognition: FakeRecognition | undefined
    class TestRecognition extends FakeRecognition {
      constructor() {
        super()
        recognition = this
      }
    }
    stubRecognition(TestRecognition)
    render(<Chat />)
    fireEvent.click(await screen.findByRole('button', { name: 'Speak your order' }))
    act(() => recognition?.onerror?.({ error: 'network' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(/browser speech service could not connect/i)
    expect(screen.getByLabelText('Message')).toBeEnabled()
  })

  it('keeps voice input available when permission status cannot be queried', async () => {
    Object.defineProperty(navigator, 'permissions', {
      configurable: true,
      value: { query: vi.fn().mockRejectedValue(new Error('permission query unsupported')) }
    })
    stubRecognition(FakeRecognition)
    render(<Chat />)
    expect(await screen.findByText(/Microphone permission could not be checked/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Speak your order' })).toBeEnabled()
    expect(screen.getByLabelText('Message')).toBeEnabled()
  })

  it('speaks replies only when read-aloud is enabled and supported', async () => {
    const speechSynthesis = stubReadAloud()
    mockApi.mockResolvedValueOnce(cart)
    mockSse.mockImplementation(async (path, onEvent) => {
      if (path === '/api/chat') onEvent({ type: 'token', text: 'Hello from Genie' })
    })

    render(<Chat />)
    fireEvent.click(await screen.findByRole('button', { name: 'Read replies aloud' }))
    fireEvent.change(screen.getByLabelText('Message'), { target: { value: 'Find dinner' } })
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))
    await waitFor(() => expect(speechSynthesis.speak).toHaveBeenCalledOnce())
    expect(speechSynthesis.speak.mock.calls[0][0].text).toBe('Hello from Genie')
  })

  it('keeps the text reply visible and explains read-aloud errors', async () => {
    let utterance: FakeUtterance | undefined
    class TrackedUtterance extends FakeUtterance {
      constructor(text: string) {
        super(text)
        utterance = this
      }
    }
    const speechSynthesis = stubReadAloud()
    Object.defineProperty(globalThis, 'SpeechSynthesisUtterance', { configurable: true, value: TrackedUtterance })
    mockSse.mockImplementation(async (path, onEvent) => {
      if (path === '/api/chat') onEvent({ type: 'token', text: 'Visible reply' })
    })

    render(<Chat />)
    fireEvent.click(await screen.findByRole('button', { name: 'Read replies aloud' }))
    fireEvent.change(screen.getByLabelText('Message'), { target: { value: 'Find dinner' } })
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))
    await waitFor(() => expect(speechSynthesis.speak).toHaveBeenCalledOnce())
    act(() => utterance?.onerror?.())
    expect(await screen.findByRole('alert')).toHaveTextContent(/Could not read the reply aloud/)
    expect(screen.getByText('Visible reply')).toBeInTheDocument()
    expect(screen.getByLabelText('Message')).toBeEnabled()
  })
})
