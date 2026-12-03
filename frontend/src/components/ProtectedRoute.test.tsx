import { cleanup, render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { AuthUser } from '../lib/types'
import { ProtectedRoute } from './ProtectedRoute'

let auth: { user: AuthUser | null; loading: boolean } = { user: null, loading: false }
vi.mock('../context/AuthContext', () => ({ useAuth: () => auth }))

const someUser = { id: 'u1', name: 'Asha' } as AuthUser

function SignInProbe() {
  const location = useLocation()
  const from = (location.state as { from?: string } | null)?.from
  return <div data-testid="sign-in">{from ? `from:${from}` : 'no-from'}</div>
}

function tree(initial: string) {
  return (
    <MemoryRouter initialEntries={[initial]}>
      <Routes>
        <Route path="/sign-in" element={<SignInProbe />} />
        <Route element={<ProtectedRoute />}>
          <Route path="/profile" element={<div data-testid="profile">profile</div>} />
          <Route path="/dashboard" element={<div data-testid="dashboard">dashboard</div>} />
        </Route>
      </Routes>
    </MemoryRouter>
  )
}

afterEach(() => {
  cleanup()
  auth = { user: null, loading: false }
})

describe('ProtectedRoute', () => {
  it('sends a visitor who is not signed in to sign-in, remembering the page they asked for', () => {
    render(tree('/profile'))
    expect(screen.getByTestId('sign-in').textContent).toBe('from:/profile')
  })

  it('shows a connecting screen, not the sign-in page, while the session is still being checked', () => {
    auth = { user: null, loading: true }
    render(tree('/profile'))
    expect(screen.getByRole('status').textContent).toContain('Connecting to FinPilot')
    expect(screen.queryByTestId('sign-in')).toBeNull()
  })

  it('lets a signed-in user through', () => {
    auth = { user: someUser, loading: false }
    render(tree('/profile'))
    expect(screen.getByTestId('profile')).toBeTruthy()
  })

  it('forgets the page they were on after an explicit sign-out, so signing back in starts at the dashboard', () => {
    auth = { user: someUser, loading: false }
    const { rerender } = render(tree('/profile'))
    expect(screen.getByTestId('profile')).toBeTruthy()

    auth = { user: null, loading: false } // the user clicks Sign out
    rerender(tree('/profile'))

    expect(screen.getByTestId('sign-in').textContent).toBe('no-from')
  })
})
