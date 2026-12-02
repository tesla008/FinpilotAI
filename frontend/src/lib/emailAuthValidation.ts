// Client-side checks for the email sign-in form. The backend enforces the same
// rules (and is the authority) — these just give friendly, instant feedback.

export const MIN_PASSWORD_LENGTH = 6
export const MAX_PASSWORD_LENGTH = 128
export const MAX_NAME_LENGTH = 80
export const MAX_EMAIL_LENGTH = 254

// Deliberately pragmatic: one @, no spaces, a dot in the domain. The server's
// validator makes the final call on edge cases.
const EMAIL_RE = /^[^\s@]+@[^\s@.]+(\.[^\s@.]+)+$/

export function validateEmail(value: string): string | null {
  const email = value.trim()
  if (!email) return 'Enter your email.'
  if (email.length > MAX_EMAIL_LENGTH || !EMAIL_RE.test(email)) return 'Enter a valid email address, like name@example.com.'
  return null
}

export function validatePassword(value: string): string | null {
  if (!value) return 'Enter a password.'
  if (value.length < MIN_PASSWORD_LENGTH) return `Use at least ${MIN_PASSWORD_LENGTH} characters.`
  if (value.length > MAX_PASSWORD_LENGTH) return `Use at most ${MAX_PASSWORD_LENGTH} characters.`
  return null
}

export function validateName(value: string): string | null {
  const name = value.replace(/\s+/g, ' ').trim()
  if (!name) return 'Enter your name.'
  if (name.length > MAX_NAME_LENGTH) return `Name can be at most ${MAX_NAME_LENGTH} characters.`
  return null
}

export type EmailAuthMode = 'signin' | 'signup'
export type EmailAuthField = 'name' | 'email' | 'password'
export type EmailAuthErrors = Partial<Record<EmailAuthField, string>>

export function validateEmailAuth(
  mode: EmailAuthMode,
  values: { name: string; email: string; password: string },
): EmailAuthErrors {
  const errors: EmailAuthErrors = {}
  if (mode === 'signup') {
    const nameError = validateName(values.name)
    if (nameError) errors.name = nameError
  }
  const emailError = validateEmail(values.email)
  if (emailError) errors.email = emailError
  const passwordError = validatePassword(values.password)
  if (passwordError) errors.password = passwordError
  return errors
}

/** Sign-in, which also creates the account for a new email: any non-empty
 * password is accepted (an existing account still needs its own password,
 * which the server checks). */
export function validateSignIn(values: { email: string; password: string }): EmailAuthErrors {
  const errors: EmailAuthErrors = {}
  const emailError = validateEmail(values.email)
  if (emailError) errors.email = emailError
  if (!values.password) errors.password = 'Enter a password.'
  else if (values.password.length > MAX_PASSWORD_LENGTH) errors.password = `Use at most ${MAX_PASSWORD_LENGTH} characters.`
  return errors
}
