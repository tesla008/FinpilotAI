import { api } from './api'
import type { AuthUser } from './types'

/**
 * The one place the UI talks to email authentication. Today it calls the
 * FastAPI endpoints; swapping in another provider means changing this file
 * only — the form and the auth context call these methods and nothing else.
 *
 * Sessions are httpOnly cookies set by the server, so there is nothing to keep
 * in localStorage here (and no token for page scripts to steal).
 */

/** Sign-in succeeded on the server but the browser didn't keep the session
 * cookie — typically third-party-cookie blocking on a cross-site deployment. */
export class SessionNotStoredError extends Error {
  constructor() {
    super("You're signed in, but your browser blocked the login cookie. Try a regular (non-private) window, or allow cookies for this site.")
    this.name = 'SessionNotStoredError'
  }
}

export const authService = {
  async signIn(email: string, password: string): Promise<AuthUser> {
    const res = await api.post<AuthUser>('/api/auth/login', { email, password })
    return res.data
  },

  async signUp(name: string, email: string, password: string): Promise<AuthUser> {
    const res = await api.post<AuthUser>('/api/auth/register', { name, email, password })
    return res.data
  },

  async signOut(): Promise<void> {
    await api.post('/api/auth/logout')
  },

  /** The signed-in user, or null when there is no valid session. */
  async getCurrentUser(): Promise<AuthUser | null> {
    try {
      const res = await api.get<AuthUser>('/api/auth/me')
      return res.data
    } catch (err) {
      const status = (err as { response?: { status?: number } }).response?.status
      if (status === 401) return null
      throw err
    }
  },

  /** There's no email service connected, so no reset email can be sent. Kept
   * as a method so the UI doesn't change when one is added. */
  async requestPasswordReset(): Promise<{ delivered: boolean }> {
    return { delivered: false }
  },
}
