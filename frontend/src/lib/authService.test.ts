import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from './api'
import { authService } from './authService'

vi.mock('./api', () => ({ api: { get: vi.fn(), post: vi.fn() } }))
const get = vi.mocked(api.get)
const post = vi.mocked(api.post)

const user = { id: 'u1', email: 'a@b.co', name: 'Asha', auth_provider: 'email' }

beforeEach(() => {
  get.mockReset()
  post.mockReset()
})

describe('authService', () => {
  it('signs in and up through the API and returns the user', async () => {
    post.mockResolvedValue({ data: user })
    expect(await authService.signIn('a@b.co', 'secret1')).toEqual(user)
    expect(post).toHaveBeenLastCalledWith('/api/auth/login', { email: 'a@b.co', password: 'secret1' })

    expect(await authService.signUp('Asha', 'a@b.co', 'secret1')).toEqual(user)
    expect(post).toHaveBeenLastCalledWith('/api/auth/register', { name: 'Asha', email: 'a@b.co', password: 'secret1' })
  })

  it('lets API errors through so the UI can show the server message', async () => {
    const err = { isAxiosError: true, response: { status: 401, data: { detail: 'Incorrect email or password.' } } }
    post.mockRejectedValue(err)
    await expect(authService.signIn('a@b.co', 'nope12')).rejects.toBe(err)
  })

  it('signs out through the API', async () => {
    post.mockResolvedValue({ data: null })
    await authService.signOut()
    expect(post).toHaveBeenCalledWith('/api/auth/logout')
  })

  it('getCurrentUser returns the user, null for "not signed in", and throws for real failures', async () => {
    get.mockResolvedValueOnce({ data: user })
    expect(await authService.getCurrentUser()).toEqual(user)

    get.mockRejectedValueOnce({ response: { status: 401 } })
    expect(await authService.getCurrentUser()).toBeNull()

    const outage = { response: { status: 500 } }
    get.mockRejectedValueOnce(outage)
    await expect(authService.getCurrentUser()).rejects.toBe(outage)
  })

  it('is honest that no reset email can be sent yet', async () => {
    expect(await authService.requestPasswordReset()).toEqual({ delivered: false })
  })
})
