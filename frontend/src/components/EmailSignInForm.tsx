import { useEffect, useId, useRef, useState } from 'react'
import { useAuth } from '../context/AuthContext'
import { SessionNotStoredError } from '../lib/authService'
import {
  MAX_EMAIL_LENGTH,
  MAX_NAME_LENGTH,
  MAX_PASSWORD_LENGTH,
  validateEmail,
  validateEmailAuth,
  type EmailAuthErrors,
  type EmailAuthField,
  type EmailAuthMode,
} from '../lib/emailAuthValidation'
import { apiErrorMessage } from '../lib/apiError'
import type { AxiosError } from 'axios'

const FIELD_ORDER: EmailAuthField[] = ['name', 'email', 'password']

// index.css has an unlayered `* { border-color }` that beats Tailwind's border
// colour utilities, so the invalid outline has to be an inline style.
const invalidStyle = (invalid: boolean) => (invalid ? { borderColor: 'var(--color-overspend)' } : undefined)
const inputClass =
  'w-full min-w-0 rounded-lg border border-border bg-card px-3.5 py-2.5 text-sm text-body outline-none placeholder:text-muted focus:ring-2 focus:ring-primary/30 disabled:opacity-60'

function Spinner() {
  return (
    <svg className="h-4 w-4 animate-spin" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <circle cx="12" cy="12" r="9" stroke="currentColor" strokeOpacity="0.3" strokeWidth="3" />
      <path d="M21 12a9 9 0 0 0-9-9" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
    </svg>
  )
}

function EyeIcon({ open }: { open: boolean }) {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7-10-7-10-7z" />
      <circle cx="12" cy="12" r="3" />
      {!open && <path d="M4 4l16 16" />}
    </svg>
  )
}

/** Sign in / create an account with email and password. Sits under the Google
 * button; on success the auth context has a user, which makes the sign-in page
 * redirect — the same path Google sign-in takes, including the onboarding quiz
 * for first-time users. */
export function EmailSignInForm() {
  const { signInWithEmail, signUpWithEmail } = useAuth()
  const uid = useId()

  const [mode, setMode] = useState<EmailAuthMode>('signin')
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [errors, setErrors] = useState<EmailAuthErrors>({})
  const [formError, setFormError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  // A ref as well as state: a second Enter/click can arrive before React has
  // re-rendered the disabled button.
  const inFlight = useRef(false)
  const fieldRefs = useRef<Partial<Record<EmailAuthField, HTMLInputElement | null>>>({})
  // Inputs are disabled while a request is in flight, and a disabled input can't
  // take focus — so a field to fix after a server error is focused only once the
  // form has been re-enabled.
  const pendingFocus = useRef<EmailAuthField | null>(null)

  useEffect(() => {
    if (!submitting && pendingFocus.current) {
      fieldRefs.current[pendingFocus.current]?.focus()
      pendingFocus.current = null
    }
  }, [submitting])

  const id = (field: string) => `${uid}-${field}`
  const errorId = (field: EmailAuthField) => `${uid}-${field}-error`
  const isSignUp = mode === 'signup'

  function focusFirstInvalid(found: EmailAuthErrors) {
    const first = FIELD_ORDER.find((f) => found[f])
    if (first) fieldRefs.current[first]?.focus()
  }

  function clearFeedback() {
    setFormError(null)
    setNotice(null)
  }

  function change(field: EmailAuthField, value: string) {
    if (field === 'name') setName(value)
    if (field === 'email') setEmail(value)
    if (field === 'password') setPassword(value)
    if (errors[field]) setErrors((e) => ({ ...e, [field]: undefined }))
    clearFeedback()
  }

  function switchMode(next: EmailAuthMode) {
    setMode(next)
    setErrors({})
    clearFeedback()
    setShowPassword(false)
  }

  function showServerError(err: unknown) {
    if (err instanceof SessionNotStoredError) {
      setFormError(err.message)
      return
    }
    const res = (err as AxiosError<{ detail?: unknown }>).response
    const detail = res?.data?.detail
    if (res?.status === 409 && typeof detail === 'string') {
      setErrors({ email: detail })
      pendingFocus.current = 'email'
      return
    }
    if (res?.status === 422 && Array.isArray(detail)) {
      const mapped: EmailAuthErrors = {}
      for (const item of detail as { loc?: (string | number)[]; msg?: string }[]) {
        const field = item.loc?.[item.loc.length - 1]
        if (field === 'name' || field === 'email' || field === 'password') {
          mapped[field] ??= (item.msg ?? 'Invalid value.').replace(/^Value error, /, '')
        }
      }
      if (Object.keys(mapped).length > 0) {
        setErrors(mapped)
        pendingFocus.current = FIELD_ORDER.find((f) => mapped[f]) ?? null
        return
      }
    }
    if (!res) {
      setFormError("Can't reach the server. Check your connection and try again.")
      return
    }
    setFormError(apiErrorMessage(err, isSignUp ? "Couldn't create your account. Please try again." : "Couldn't sign you in. Please try again."))
  }

  async function submit() {
    if (inFlight.current) return

    const found = validateEmailAuth(mode, { name, email, password })
    if (Object.keys(found).length > 0) {
      setErrors(found)
      clearFeedback()
      focusFirstInvalid(found)
      return
    }

    inFlight.current = true
    setSubmitting(true)
    setErrors({})
    clearFeedback()
    try {
      if (isSignUp) await signUpWithEmail(name.replace(/\s+/g, ' ').trim(), email.trim(), password)
      else await signInWithEmail(email.trim(), password)
      // Success: the context now holds the user and the sign-in page redirects.
    } catch (err) {
      showServerError(err)
    } finally {
      inFlight.current = false
      setSubmitting(false)
    }
  }

  function forgotPassword() {
    const emailError = validateEmail(email)
    if (emailError) {
      setErrors({ email: emailError })
      fieldRefs.current.email?.focus()
      return
    }
    setErrors({})
    setFormError(null)
    // Be straight about it: no email service is connected, so nothing was sent.
    setNotice(`We can't email a reset link to ${email.trim()} yet — password reset by email isn't set up. You can create a new account instead.`)
  }

  const fieldError = (field: EmailAuthField) =>
    errors[field] ? (
      <p id={errorId(field)} className="mt-1 text-xs text-overspend-ink">
        {errors[field]}
      </p>
    ) : null

  const aria = (field: EmailAuthField) => ({
    'aria-invalid': errors[field] ? true : undefined,
    'aria-describedby': errors[field] ? errorId(field) : undefined,
  })

  return (
    <form
      noValidate
      aria-label={isSignUp ? 'Create an account with email' : 'Sign in with email'}
      onSubmit={(e) => {
        e.preventDefault()
        void submit()
      }}
      className="space-y-4 text-left"
    >
      {isSignUp && (
        <div>
          <label htmlFor={id('name')} className="mb-1.5 block text-xs font-medium text-secondary">
            Full name
          </label>
          <input
            id={id('name')}
            ref={(el) => {
              fieldRefs.current.name = el
            }}
            type="text"
            autoComplete="name"
            maxLength={MAX_NAME_LENGTH + 20}
            placeholder="Asha Rao"
            value={name}
            disabled={submitting}
            onChange={(e) => change('name', e.target.value)}
            className={inputClass}
            style={invalidStyle(Boolean(errors.name))}
            {...aria('name')}
          />
          {fieldError('name')}
        </div>
      )}

      <div>
        <label htmlFor={id('email')} className="mb-1.5 block text-xs font-medium text-secondary">
          Email
        </label>
        <input
          id={id('email')}
          ref={(el) => {
            fieldRefs.current.email = el
          }}
          type="email"
          inputMode="email"
          autoComplete="email"
          autoCapitalize="none"
          spellCheck={false}
          maxLength={MAX_EMAIL_LENGTH}
          placeholder="you@example.com"
          value={email}
          disabled={submitting}
          onChange={(e) => change('email', e.target.value)}
          className={inputClass}
          style={invalidStyle(Boolean(errors.email))}
          {...aria('email')}
        />
        {fieldError('email')}
      </div>

      <div>
        <div className="mb-1.5 flex items-baseline justify-between">
          <label htmlFor={id('password')} className="block text-xs font-medium text-secondary">
            Password
          </label>
          {!isSignUp && (
            <button type="button" onClick={forgotPassword} disabled={submitting} className="text-xs font-semibold text-primary hover:underline disabled:opacity-60">
              Forgot password?
            </button>
          )}
        </div>
        <div className="relative">
          <input
            id={id('password')}
            ref={(el) => {
              fieldRefs.current.password = el
            }}
            type={showPassword ? 'text' : 'password'}
            autoComplete={isSignUp ? 'new-password' : 'current-password'}
            maxLength={MAX_PASSWORD_LENGTH + 20}
            placeholder={isSignUp ? 'At least 6 characters' : 'Your password'}
            value={password}
            disabled={submitting}
            onChange={(e) => change('password', e.target.value)}
            className={`${inputClass} pr-11`}
            style={invalidStyle(Boolean(errors.password))}
            {...aria('password')}
          />
          <button
            type="button"
            onClick={() => setShowPassword((v) => !v)}
            aria-label={showPassword ? 'Hide password' : 'Show password'}
            aria-pressed={showPassword}
            className="absolute inset-y-0 right-0 flex w-11 items-center justify-center rounded-r-lg text-muted hover:text-heading focus:text-heading focus:outline-none"
          >
            <EyeIcon open={showPassword} />
          </button>
        </div>
        {fieldError('password')}
      </div>

      {formError && (
        <p role="alert" className="rounded-lg bg-overspend-soft px-3.5 py-2.5 text-sm text-overspend-ink">
          {formError}
        </p>
      )}

      {notice && (
        <p role="status" className="rounded-lg bg-warning-soft px-3.5 py-2.5 text-sm text-warning-ink">
          {notice}
        </p>
      )}

      <button
        type="submit"
        disabled={submitting}
        className="flex w-full items-center justify-center gap-2 rounded-sm bg-primary px-5 py-2.5 text-sm font-semibold text-white transition hover:brightness-110 disabled:cursor-not-allowed disabled:opacity-70"
      >
        {submitting && <Spinner />}
        {submitting ? (isSignUp ? 'Creating account…' : 'Signing in…') : isSignUp ? 'Create account' : 'Sign in'}
      </button>

      <p className="text-center text-sm text-secondary">
        {isSignUp ? 'Already have an account?' : "Don't have an account?"}{' '}
        <button
          type="button"
          onClick={() => switchMode(isSignUp ? 'signin' : 'signup')}
          disabled={submitting}
          className="font-semibold text-primary hover:underline disabled:opacity-60"
        >
          {isSignUp ? 'Sign in' : 'Create account'}
        </button>
      </p>

      <p className="text-center text-xs text-muted">
        New here? Choose <strong className="font-semibold text-secondary">Create account</strong> — any email and a password with 6+ characters works.
      </p>
    </form>
  )
}
