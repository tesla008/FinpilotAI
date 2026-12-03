import { useEffect, useState } from 'react'
import { Navigate, useLocation, useNavigate } from 'react-router-dom'
import { motion } from 'framer-motion'
import { useAuth } from '../context/AuthContext'
import { GoogleSignInButton } from '../components/GoogleSignInButton'
import { EmailSignInForm } from '../components/EmailSignInForm'
import { BrandMark } from '../components/BrandMark'
import { api } from '../lib/api'
import { apiErrorMessage } from '../lib/apiError'
import { SERVER_WAKING_HINT, useSlowHint } from '../lib/useSlowHint'
import { ConnectingScreen } from '../components/ConnectingScreen'

export function SignInPage() {
  const { user, loading, refreshUser } = useAuth()
  const location = useLocation()
  const navigate = useNavigate()
  const from = (location.state as { from?: string } | null)?.from ?? '/dashboard'
  const [startingDemo, setStartingDemo] = useState(false)
  const [demoError, setDemoError] = useState<string | null>(null)
  const demoSlow = useSlowHint(startingDemo)
  // Only offer Google sign-in when the backend can actually verify it.
  const [googleEnabled, setGoogleEnabled] = useState(false)

  useEffect(() => {
    api
      .get<{ google_sign_in?: boolean }>('/settings')
      .then((res) => setGoogleEnabled(res.data.google_sign_in === true))
      .catch(() => setGoogleEnabled(false))
  }, [])

  // Never a blank page: on a sleeping backend this check can take a minute.
  if (loading) return <ConnectingScreen />
  if (user) return <Navigate to={from} replace />

  async function handleTryDemo() {
    setStartingDemo(true)
    setDemoError(null)
    try {
      await api.post('/api/demo/try')
      await refreshUser()
      navigate('/dashboard')
    } catch (err) {
      setDemoError(apiErrorMessage(err, "Couldn't start the demo. Please try again."))
    } finally {
      setStartingDemo(false)
    }
  }

  return (
    <div className="ambient ambient-strong flex min-h-screen items-center justify-center overflow-hidden bg-canvas px-4 py-10">
      <motion.div
        className="w-full max-w-md rounded-xl border border-white/60 bg-card/85 p-7 text-center shadow-[var(--shadow-card-hover)] backdrop-blur-xl sm:p-9"
        initial={{ opacity: 0, y: 20, scale: 0.98 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        transition={{ duration: 0.6, ease: [0.16, 1, 0.3, 1] }}
      >
        <div className="mb-6 flex justify-center">
          <BrandMark size={28} />
        </div>

        <h1 className="font-heading text-h4 font-bold text-heading">Sign in to see your financial future</h1>

        {googleEnabled && (
          <>
            <div className="mt-7 mb-5">
              <GoogleSignInButton />
            </div>

            <div className="mb-5 flex items-center gap-3 text-xs font-medium text-muted" role="separator" aria-label="or">
              <span className="h-px flex-1 bg-hairline" />
              or
              <span className="h-px flex-1 bg-hairline" />
            </div>
          </>
        )}

        <div className={googleEnabled ? 'mb-6' : 'mt-7 mb-6'}>
          <EmailSignInForm />
        </div>

        <button
          onClick={handleTryDemo}
          disabled={startingDemo}
          className="mb-6 text-sm font-medium text-primary hover:underline disabled:opacity-60"
        >
          {startingDemo ? 'Starting demo…' : 'Or try a demo — no sign-in needed'}
        </button>
        {demoSlow && <p className="-mt-4 mb-6 text-xs text-muted">{SERVER_WAKING_HINT}</p>}
        {demoError && (
          <p role="alert" className="-mt-4 mb-6 rounded-lg bg-overspend-soft px-3.5 py-2.5 text-sm text-overspend-ink">
            {demoError}
          </p>
        )}

        <p className="text-xs leading-relaxed text-muted">
          We only read your name, email, and profile picture — never your Gmail, Drive, or any bank account.
        </p>
      </motion.div>
    </div>
  )
}
