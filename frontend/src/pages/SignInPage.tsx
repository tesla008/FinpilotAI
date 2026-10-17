import { useState } from 'react'
import { Navigate, useLocation, useNavigate } from 'react-router-dom'
import { useAuth } from '../context/AuthContext'
import { GoogleSignInButton } from '../components/GoogleSignInButton'
import { BrandMark } from '../components/BrandMark'
import { api } from '../lib/api'
import { apiErrorMessage } from '../lib/apiError'

export function SignInPage() {
  const { user, loading, refreshUser } = useAuth()
  const location = useLocation()
  const navigate = useNavigate()
  const from = (location.state as { from?: string } | null)?.from ?? '/dashboard'
  const [startingDemo, setStartingDemo] = useState(false)
  const [demoError, setDemoError] = useState<string | null>(null)

  if (loading) return null
  if (user) return <Navigate to={from} replace />

  async function handleTryDemo() {
    setStartingDemo(true)
    setDemoError(null)
    try {
      // The free-tier API can take a while to wake up, so allow for it.
      await api.post('/api/demo/try', undefined, { timeout: 60_000 })
      // The server said yes; make sure the browser actually kept the session
      // before heading to a page that would just bounce back here.
      try {
        await api.get('/api/auth/me')
      } catch {
        setDemoError(
          "The demo started, but your browser blocked the login cookie. Allow third-party cookies for this site (or use a normal Chrome window, not private mode) and try again.",
        )
        return
      }
      await refreshUser()
      navigate('/dashboard')
    } catch (err) {
      setDemoError(apiErrorMessage(err, "Couldn't start the demo. Please try again."))
    } finally {
      setStartingDemo(false)
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-canvas px-4">
      <div className="w-full max-w-sm rounded-lg bg-card p-9 text-center shadow-[var(--shadow-card)]">
        <div className="mb-6 flex justify-center">
          <BrandMark size={28} />
        </div>

        <h1 className="font-heading text-h4 font-bold text-heading">Sign in to see your financial future</h1>

        <div className="mt-7 mb-5">
          <GoogleSignInButton />
        </div>

        <button
          onClick={handleTryDemo}
          disabled={startingDemo}
          className="mb-6 text-sm font-medium text-primary hover:underline disabled:opacity-60"
        >
          {startingDemo ? 'Starting demo…' : 'Or try a demo — no sign-in needed'}
        </button>

        {demoError && (
          <p role="alert" className="mb-4 -mt-3 text-sm text-red-600">
            {demoError}
          </p>
        )}

        <p className="text-xs leading-relaxed text-muted">
          We only read your name, email, and profile picture — never your Gmail, Drive, or any bank account.
        </p>
      </div>
    </div>
  )
}
