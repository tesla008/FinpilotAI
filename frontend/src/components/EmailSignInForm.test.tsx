import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { SessionNotStoredError } from '../lib/authService'
import { EmailSignInForm } from './EmailSignInForm'

const signInWithEmail = vi.fn()
const signUpWithEmail = vi.fn()
vi.mock('../context/AuthContext', () => ({ useAuth: () => ({ signInWithEmail, signUpWithEmail }) }))

function axiosError(status: number | null, detail?: unknown) {
  return { isAxiosError: true, response: status === null ? undefined : { status, data: { detail } } }
}

const emailInput = () => screen.getByLabelText('Email') as HTMLInputElement
const passwordInput = () => screen.getByLabelText('Password') as HTMLInputElement
const nameInput = () => screen.getByLabelText('Full name') as HTMLInputElement
// The form's real submit button (the Sign in / Create account *toggle* is a different, type=button element).
const submitButton = () => document.querySelector('button[type=submit]') as HTMLButtonElement

async function goToSignUp(user: ReturnType<typeof userEvent.setup>) {
  // two buttons say "Create account" once in sign-in mode: only the toggle link exists then
  await user.click(screen.getByRole('button', { name: 'Create account' }))
}

beforeEach(() => {
  signInWithEmail.mockReset()
  signUpWithEmail.mockReset()
})
afterEach(cleanup)

describe('EmailSignInForm: layout and accessibility', () => {
  it('shows a labelled email + password form with the helpful hint', () => {
    render(<EmailSignInForm />)
    expect(screen.getByRole('form', { name: 'Sign in with email' })).toBeTruthy()
    expect(emailInput().type).toBe('email')
    expect(passwordInput().type).toBe('password')
    expect(screen.queryByLabelText('Full name')).toBeNull() // only when creating an account
    expect(screen.getByRole('button', { name: 'Forgot password?' })).toBeTruthy()
    expect(screen.getByText(/any email and a password with 6\+ characters/i)).toBeTruthy()
  })

  it('switches between Sign in and Create account, keeping the email', async () => {
    const user = userEvent.setup()
    render(<EmailSignInForm />)
    await user.type(emailInput(), 'asha@example.com')

    await goToSignUp(user)
    expect(screen.getByRole('form', { name: 'Create an account with email' })).toBeTruthy()
    expect(nameInput()).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Forgot password?' })).toBeNull()
    expect(submitButton().textContent).toBe('Create account')
    expect(emailInput().value).toBe('asha@example.com')

    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(screen.queryByLabelText('Full name')).toBeNull()
    expect(submitButton().textContent).toBe('Sign in')
  })

  it('has a show/hide password toggle', async () => {
    const user = userEvent.setup()
    render(<EmailSignInForm />)
    await user.type(passwordInput(), 'hunter22')

    const toggle = screen.getByRole('button', { name: 'Show password' })
    expect(toggle.getAttribute('aria-pressed')).toBe('false')
    await user.click(toggle)
    expect(passwordInput().type).toBe('text')
    expect(screen.getByRole('button', { name: 'Hide password' }).getAttribute('aria-pressed')).toBe('true')
    await user.click(screen.getByRole('button', { name: 'Hide password' }))
    expect(passwordInput().type).toBe('password')
    expect(passwordInput().value).toBe('hunter22') // toggling never loses what was typed
  })
})

describe('EmailSignInForm: validation (nothing is sent until it is valid)', () => {
  it('shows friendly errors under each empty field and focuses the first', async () => {
    const user = userEvent.setup()
    render(<EmailSignInForm />)
    await user.click(submitButton())

    expect(screen.getByText('Enter your email.')).toBeTruthy()
    expect(screen.getByText('Enter a password.')).toBeTruthy()
    expect(emailInput().getAttribute('aria-invalid')).toBe('true')
    expect(emailInput().getAttribute('aria-describedby')).toBe(screen.getByText('Enter your email.').id)
    expect(document.activeElement).toBe(emailInput())
    expect(signInWithEmail).not.toHaveBeenCalled()
  })

  it('rejects a malformed email and a too-short password', async () => {
    const user = userEvent.setup()
    render(<EmailSignInForm />)
    await user.type(emailInput(), 'not-an-email')
    await user.type(passwordInput(), '12345')
    await user.click(submitButton())

    expect(screen.getByText('Enter a valid email address, like name@example.com.')).toBeTruthy()
    expect(screen.getByText('Use at least 6 characters.')).toBeTruthy()
    expect(signInWithEmail).not.toHaveBeenCalled()
  })

  it('also requires a name when creating an account', async () => {
    const user = userEvent.setup()
    render(<EmailSignInForm />)
    await goToSignUp(user)
    await user.type(emailInput(), 'a@b.co')
    await user.type(passwordInput(), 'secret1')
    await user.click(submitButton())

    expect(screen.getByText('Enter your name.')).toBeTruthy()
    expect(document.activeElement).toBe(nameInput())
    expect(signUpWithEmail).not.toHaveBeenCalled()
  })

  it('clears an error as soon as the user starts fixing it', async () => {
    const user = userEvent.setup()
    render(<EmailSignInForm />)
    await user.click(submitButton())
    expect(screen.getByText('Enter your email.')).toBeTruthy()
    await user.type(emailInput(), 'a')
    expect(screen.queryByText('Enter your email.')).toBeNull()
  })
})

describe('EmailSignInForm: signing in and creating an account', () => {
  it('signs in with the trimmed email and the password exactly as typed', async () => {
    signInWithEmail.mockResolvedValue(undefined)
    const user = userEvent.setup()
    render(<EmailSignInForm />)
    await user.type(emailInput(), '  asha@example.com  ')
    await user.type(passwordInput(), ' sp aced1 ')
    await user.click(submitButton())

    await waitFor(() => expect(signInWithEmail).toHaveBeenCalledTimes(1))
    expect(signInWithEmail).toHaveBeenCalledWith('asha@example.com', ' sp aced1 ')
  })

  it('creates an account with a cleaned-up name', async () => {
    signUpWithEmail.mockResolvedValue(undefined)
    const user = userEvent.setup()
    render(<EmailSignInForm />)
    await goToSignUp(user)
    await user.type(nameInput(), '  Asha    Rao ')
    await user.type(emailInput(), 'asha@example.com')
    await user.type(passwordInput(), 'secret1')
    await user.click(submitButton())

    await waitFor(() => expect(signUpWithEmail).toHaveBeenCalledWith('Asha Rao', 'asha@example.com', 'secret1'))
    expect(signInWithEmail).not.toHaveBeenCalled()
  })

  it('submits when Enter is pressed in the password field', async () => {
    signInWithEmail.mockResolvedValue(undefined)
    const user = userEvent.setup()
    render(<EmailSignInForm />)
    await user.type(emailInput(), 'a@b.co')
    await user.type(passwordInput(), 'secret1{Enter}')
    await waitFor(() => expect(signInWithEmail).toHaveBeenCalledTimes(1))
  })

  it('shows a spinner and disables everything while signing in, and ignores a second submit', async () => {
    let finish: () => void = () => {}
    signInWithEmail.mockReturnValue(new Promise<void>((resolve) => (finish = resolve)))
    const user = userEvent.setup()
    render(<EmailSignInForm />)
    await user.type(emailInput(), 'a@b.co')
    await user.type(passwordInput(), 'secret1{Enter}{Enter}')

    const button = submitButton()
    expect(button.textContent).toContain('Signing in…')
    expect(button.disabled).toBe(true)
    expect(button.querySelector('svg.animate-spin')).toBeTruthy()
    expect(emailInput().disabled).toBe(true)
    expect(passwordInput().disabled).toBe(true)
    expect(signInWithEmail).toHaveBeenCalledTimes(1)

    finish()
    await waitFor(() => expect(submitButton().disabled).toBe(false))
    expect(signInWithEmail).toHaveBeenCalledTimes(1)
  })
})

describe('EmailSignInForm: errors are visible, never silent', () => {
  async function submitValid(user: ReturnType<typeof userEvent.setup>) {
    await user.type(emailInput(), 'a@b.co')
    await user.type(passwordInput(), 'secret1')
    await user.click(submitButton())
  }

  it('shows the server message for a wrong password and keeps what was typed', async () => {
    signInWithEmail.mockRejectedValue(axiosError(401, 'Incorrect email or password. If you signed up with Google, use Continue with Google.'))
    const user = userEvent.setup()
    render(<EmailSignInForm />)
    await submitValid(user)

    expect((await screen.findByRole('alert')).textContent).toContain('Incorrect email or password')
    expect(emailInput().value).toBe('a@b.co')
    expect(passwordInput().value).toBe('secret1')
    expect(submitButton().disabled).toBe(false) // can correct and retry
  })

  it('puts "email already registered" on the email field when creating an account', async () => {
    signUpWithEmail.mockRejectedValue(axiosError(409, 'An account with this email already exists. Try signing in instead.'))
    const user = userEvent.setup()
    render(<EmailSignInForm />)
    await goToSignUp(user)
    await user.type(nameInput(), 'Asha')
    await submitValid(user)

    const message = await screen.findByText('An account with this email already exists. Try signing in instead.')
    expect(emailInput().getAttribute('aria-describedby')).toBe(message.id)
    expect(document.activeElement).toBe(emailInput())
  })

  it('maps a server-side 422 onto the right field', async () => {
    signInWithEmail.mockRejectedValue(axiosError(422, [{ loc: ['body', 'email'], msg: 'value is not a valid email address' }]))
    const user = userEvent.setup()
    render(<EmailSignInForm />)
    await submitValid(user)
    expect(await screen.findByText('value is not a valid email address')).toBeTruthy()
    expect(emailInput().getAttribute('aria-invalid')).toBe('true')
  })

  it.each([
    [429, 'Too many failed attempts. Please wait a few minutes and try again.'],
    [500, "Couldn't save"],
  ])('shows the server message for HTTP %i', async (status, message) => {
    signInWithEmail.mockRejectedValue(axiosError(status, message))
    const user = userEvent.setup()
    render(<EmailSignInForm />)
    await submitValid(user)
    expect((await screen.findByRole('alert')).textContent).toContain(message)
  })

  it('explains an unreachable server', async () => {
    signInWithEmail.mockRejectedValue(axiosError(null))
    const user = userEvent.setup()
    render(<EmailSignInForm />)
    await submitValid(user)
    expect((await screen.findByRole('alert')).textContent).toContain("Can't reach the server")
  })

  it('explains it when the browser blocked the login cookie', async () => {
    signInWithEmail.mockRejectedValue(new SessionNotStoredError())
    const user = userEvent.setup()
    render(<EmailSignInForm />)
    await submitValid(user)
    expect((await screen.findByRole('alert')).textContent).toContain('blocked the login cookie')
  })

  it('does not leave a stale error behind after switching modes', async () => {
    signInWithEmail.mockRejectedValue(axiosError(401, 'Incorrect email or password.'))
    const user = userEvent.setup()
    render(<EmailSignInForm />)
    await submitValid(user)
    await screen.findByRole('alert')
    await goToSignUp(user)
    expect(screen.queryByRole('alert')).toBeNull()
  })
})

describe('EmailSignInForm: forgot password', () => {
  it('asks for a valid email first', async () => {
    const user = userEvent.setup()
    render(<EmailSignInForm />)
    await user.click(screen.getByRole('button', { name: 'Forgot password?' }))
    expect(screen.getByText('Enter your email.')).toBeTruthy()
    expect(document.activeElement).toBe(emailInput())
  })

  it("is honest that no reset email can be sent, instead of claiming one was", async () => {
    const user = userEvent.setup()
    render(<EmailSignInForm />)
    await user.type(emailInput(), 'asha@example.com')
    await user.click(screen.getByRole('button', { name: 'Forgot password?' }))

    const notice = screen.getByRole('status')
    expect(notice.textContent).toContain('asha@example.com')
    expect(notice.textContent).toMatch(/isn't set up/)
    expect(notice.textContent).not.toMatch(/link sent/i)
    expect(signInWithEmail).not.toHaveBeenCalled()
  })
})
