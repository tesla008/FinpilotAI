import { cleanup, render, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '../lib/api'
import { AuthProvider, useAuth } from './AuthContext'

vi.mock('../lib/api', () => ({ api: { get: vi.fn(), post: vi.fn() } }))
const get = vi.mocked(api.get)
const post = vi.mocked(api.post)

const emailUser = { id: 'u1', email: 'a@b.co', name: 'Asha', auth_provider: 'email', onboarding_status: 'not_started' }

let ctx: ReturnType<typeof useAuth>
function Capture() {
  ctx = useAuth()
  return <div data-testid="user">{ctx.user?.email ?? 'nobody'}</div>
}

function routes({ meAfterLogin }: { meAfterLogin: 'ok' | 'unauthorized' }) {
  let loggedIn = false
  post.mockImplementation((async (url: string) => {
    if (url === '/api/auth/login' || url === '/api/auth/register') {
      loggedIn = true
      return { data: emailUser }
    }
    return { data: null }
  }) as typeof api.post)
  get.mockImplementation((async (url: string) => {
    if (url === '/api/auth/me') {
      if (loggedIn && meAfterLogin === 'ok') return { data: emailUser }
      throw { response: { status: 401 } }
    }
    if (url === '/api/onboarding/profile') return { data: { status: 'not_started', goals: [], answers: {} } }
    throw { response: { status: 404 } }
  }) as typeof api.get)
}

async function mount() {
  const view = render(
    <AuthProvider>
      <Capture />
    </AuthProvider>,
  )
  await waitFor(() => expect(ctx.loading).toBe(false))
  return view
}

beforeEach(() => {
  get.mockReset()
  post.mockReset()
})
afterEach(cleanup)

describe('AuthProvider: email sign-in', () => {
  it('signs in, loads the session, and exposes the user', async () => {
    routes({ meAfterLogin: 'ok' })
    const view = await mount()
    expect(view.getByTestId('user').textContent).toBe('nobody')

    await ctx.signInWithEmail('a@b.co', 'secret1')

    await waitFor(() => expect(view.getByTestId('user').textContent).toBe('a@b.co'))
    expect(ctx.user?.auth_provider).toBe('email')
    expect(ctx.profile).not.toBeNull() // same session bootstrap Google sign-in gets
  })

  it('signs up the same way', async () => {
    routes({ meAfterLogin: 'ok' })
    const view = await mount()
    await ctx.signUpWithEmail('Asha', 'a@b.co', 'secret1')
    await waitFor(() => expect(view.getByTestId('user').textContent).toBe('a@b.co'))
    expect(post).toHaveBeenCalledWith('/api/auth/register', { name: 'Asha', email: 'a@b.co', password: 'secret1' })
  })

  it('refuses to pretend the user is signed in when the browser dropped the cookie', async () => {
    routes({ meAfterLogin: 'unauthorized' }) // server says 200, then /me is 401: blocked third-party cookie
    const view = await mount()

    await expect(ctx.signInWithEmail('a@b.co', 'secret1')).rejects.toThrow(/blocked the login cookie/)
    expect(view.getByTestId('user').textContent).toBe('nobody')
  })

  it('passes a wrong-password error straight through and stays signed out', async () => {
    const err = { isAxiosError: true, response: { status: 401, data: { detail: 'Incorrect email or password.' } } }
    post.mockRejectedValue(err)
    get.mockRejectedValue({ response: { status: 401 } })
    const view = await mount()

    await expect(ctx.signInWithEmail('a@b.co', 'wrong1')).rejects.toBe(err)
    expect(view.getByTestId('user').textContent).toBe('nobody')
  })
})
