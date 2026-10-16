import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '../lib/api'
import { AddTransactionForm } from './AddTransactionForm'
import type { Category } from '../lib/types'

vi.mock('../lib/api', () => ({ api: { post: vi.fn() } }))

const post = vi.mocked(api.post)


const categories: Category[] = [
  { id: 'cat-food', name: 'Food', is_system: true },
  { id: 'cat-rent', name: 'Rent', is_system: true },
]

function axiosError(status: number | null, data?: unknown, code?: string) {
  return { isAxiosError: true, code, response: status === null ? undefined : { status, data } }
}

function setup(props: Partial<React.ComponentProps<typeof AddTransactionForm>> = {}) {
  const onAdded = vi.fn()
  const onClose = vi.fn()
  const user = userEvent.setup()
  render(<AddTransactionForm categories={categories} onAdded={onAdded} onClose={onClose} {...props} />)
  return { user, onAdded, onClose }
}

const amount = () => screen.getByLabelText('Amount (₹)') as HTMLInputElement
const description = () => screen.getByLabelText('Description') as HTMLInputElement
const date = () => screen.getByLabelText('Date') as HTMLInputElement
const submit = () => screen.getByRole('button', { name: /add expense|add income|adding|try again/i })

async function fillValid(user: ReturnType<typeof userEvent.setup>, amountText = '1,200.50', desc = 'Swiggy dinner') {
  await user.type(amount(), amountText)
  await user.type(description(), desc)
}

beforeEach(() => {
  post.mockReset() // braces matter: a returned function would be run as a cleanup callback
})
afterEach(cleanup)

describe('validation (nothing is sent until the form is valid)', () => {
  it('has a labelled control for every field', () => {
    setup()
    for (const label of ['Amount (₹)', 'Date', 'Description', 'Category']) expect(screen.getByLabelText(label)).toBeTruthy()
    expect(screen.getByRole('radio', { name: /expense/i })).toBeTruthy()
    expect(screen.getByRole('radio', { name: /income/i })).toBeTruthy()
  })

  it('shows required-field errors next to the right fields and focuses the first one', async () => {
    const { user } = setup()
    await user.click(submit())

    expect(screen.getByText('Enter an amount.')).toBeTruthy()
    expect(screen.getByText('Enter a description.')).toBeTruthy()
    expect(amount().getAttribute('aria-invalid')).toBe('true')
    expect(amount().getAttribute('aria-describedby')).toBe(screen.getByText('Enter an amount.').id)
    expect(description().getAttribute('aria-invalid')).toBe('true')
    expect(document.activeElement).toBe(amount())
    expect(post).not.toHaveBeenCalled()
  })

  it.each([
    ['abc', 'Enter a valid amount, like 1,200.50.'],
    ['0', "Amount can't be zero."],
    ['1.005', 'An amount can have at most 2 decimal places.'],
    ['-5', 'Enter the amount without a minus sign — choose Expense or Income instead.'],
    ['99999999', "Amount can't be more than ₹2,00,00,000."],
  ])('rejects the amount %j with a clear message', async (text, message) => {
    const { user } = setup()
    await user.type(description(), 'Lunch')
    await user.type(amount(), text)
    await user.click(submit())

    expect(screen.getByText(message)).toBeTruthy()
    expect(post).not.toHaveBeenCalled()
  })

  it('rejects a future date and a blank-looking description', async () => {
    const { user } = setup()
    await user.type(amount(), '50')
    fireEvent.change(date(), { target: { value: '2999-01-01' } })
    await user.type(description(), '   ')
    await user.click(submit())

    expect(screen.getByText("Date can't be in the future.")).toBeTruthy()
    expect(screen.getByText('Enter a description.')).toBeTruthy()
    expect(post).not.toHaveBeenCalled()
  })

  it('clears a field error as soon as the user starts fixing it', async () => {
    const { user } = setup()
    await user.click(submit())
    expect(screen.getByText('Enter an amount.')).toBeTruthy()
    await user.type(amount(), '5')
    expect(screen.queryByText('Enter an amount.')).toBeNull()
  })

  it('limits the description length in the input itself', () => {
    setup()
    expect(description().maxLength).toBe(255)
  })
})

describe('saving', () => {
  it('sends an expense as a negative amount in paise, cleaned, with a request timeout', async () => {
    post.mockResolvedValue({ data: { id: 't1', description: 'Swiggy dinner' } })
    const { user, onAdded } = setup()
    await fillValid(user, '1,200.50', '  Swiggy   dinner ')
    await user.selectOptions(screen.getByLabelText('Category'), 'cat-food')
    await user.click(submit())

    await waitFor(() => expect(onAdded).toHaveBeenCalledTimes(1))
    expect(post).toHaveBeenCalledTimes(1)
    const [url, body, config] = post.mock.calls[0]
    expect(url).toBe('/transactions')
    expect(body).toMatchObject({ description: 'Swiggy dinner', amount_minor: -120050, category_id: 'cat-food', allow_duplicate: false })
    expect((config as { timeout: number }).timeout).toBeGreaterThan(0)
  })

  it('sends income as a positive amount and auto-categorizes by default', async () => {
    post.mockResolvedValue({ data: { id: 't2', description: 'Salary' } })
    const { user } = setup()
    await user.click(screen.getByRole('radio', { name: /income/i }))
    await fillValid(user, '55,000', 'Salary')
    await user.click(submit())

    await waitFor(() => expect(post).toHaveBeenCalledTimes(1))
    expect(post.mock.calls[0][1]).toMatchObject({ amount_minor: 5500000, category_id: null })
  })

  it('shows a loading state and cannot be submitted twice', async () => {
    let finish: (value: unknown) => void = () => {}
    post.mockReturnValue(new Promise((resolve) => (finish = resolve)))
    const { user, onAdded } = setup()
    await fillValid(user)

    const button = submit()
    await user.dblClick(button) // a nervous double click
    expect(post).toHaveBeenCalledTimes(1)
    expect(button.textContent).toBe('Adding…')
    expect((button as HTMLButtonElement).disabled).toBe(true)
    expect(amount().disabled).toBe(true)
    expect(onAdded).not.toHaveBeenCalled() // nothing has "succeeded" yet

    finish({ data: { id: 't3', description: 'Swiggy dinner' } })
    await waitFor(() => expect(onAdded).toHaveBeenCalledTimes(1))
    expect(post).toHaveBeenCalledTimes(1)
  })

  it('shows a success state with the saved amount, and lets you add another', async () => {
    post.mockResolvedValue({ data: { id: 't4', description: 'Swiggy dinner' } })
    const { user } = setup()
    await user.click(screen.getByRole('radio', { name: /income/i }))
    await fillValid(user)
    await user.click(submit())

    const status = await screen.findByRole('status')
    expect(status.textContent).toContain('Added')
    expect(status.textContent).toContain('₹1,200.50')
    expect(status.textContent).toContain('Swiggy dinner')

    await user.click(screen.getByRole('button', { name: 'Add another' }))
    expect(amount().value).toBe('')
    expect(description().value).toBe('')
    expect((screen.getByRole('radio', { name: /income/i }) as HTMLInputElement).checked).toBe(true) // keeps the type
  })

  it('warns when the list is filtered, since the new row may be hidden', async () => {
    post.mockResolvedValue({ data: { id: 't5', description: 'Swiggy dinner' } })
    const { user } = setup({ filtersActive: true })
    await fillValid(user)
    await user.click(submit())
    expect((await screen.findByRole('status')).textContent).toContain('Filters are on')
  })
})

describe('errors (the form never fails silently)', () => {
  it('puts a server-side 422 next to the field it names and keeps what was typed', async () => {
    post.mockRejectedValue(axiosError(422, { detail: [{ loc: ['body', 'category_id'], msg: "That category doesn't exist." }] }))
    const { user, onAdded } = setup()
    await fillValid(user)
    await user.click(submit())

    const message = await screen.findByText("That category doesn't exist.")
    expect(screen.getByLabelText('Category').getAttribute('aria-describedby')).toBe(message.id)
    expect(screen.getByLabelText('Category').getAttribute('aria-invalid')).toBe('true')
    expect(amount().value).toBe('1,200.50')
    expect(description().value).toBe('Swiggy dinner')
    expect(onAdded).not.toHaveBeenCalled()
    expect((submit() as HTMLButtonElement).disabled).toBe(false) // can fix and resubmit
  })

  it('shows an unreachable-server error with a retry that then succeeds', async () => {
    post.mockRejectedValueOnce(axiosError(null, undefined, 'ERR_NETWORK'))
    const { user, onAdded } = setup()
    await fillValid(user)
    await user.click(submit())

    expect((await screen.findByRole('alert')).textContent).toContain("Can't reach the server")
    expect(onAdded).not.toHaveBeenCalled()
    expect(amount().value).toBe('1,200.50')

    post.mockResolvedValueOnce({ data: { id: 't6', description: 'Swiggy dinner' } })
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    await waitFor(() => expect(onAdded).toHaveBeenCalledTimes(1))
    expect(post).toHaveBeenCalledTimes(2)
  })

  it('explains a timeout and says retrying is safe', async () => {
    post.mockRejectedValue(axiosError(null, undefined, 'ECONNABORTED'))
    const { user } = setup()
    await fillValid(user)
    await user.click(submit())

    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toContain('taking too long')
    expect(alert.textContent).toContain('safely try again')
  })

  it('shows the server message for a 500', async () => {
    post.mockRejectedValue(axiosError(500, { detail: "Couldn't save the transaction. Nothing was changed — please try again." }))
    const { user, onAdded } = setup()
    await fillValid(user)
    await user.click(submit())

    expect((await screen.findByRole('alert')).textContent).toContain("Couldn't save the transaction. Nothing was changed")
    expect(onAdded).not.toHaveBeenCalled()
  })

  it('flags a probable duplicate and only adds it after explicit confirmation', async () => {
    post.mockRejectedValueOnce(
      axiosError(409, { detail: { code: 'possible_duplicate', message: 'An identical transaction was just added.', existing_id: 'x' } }),
    )
    const { user, onAdded } = setup()
    await fillValid(user)
    await user.click(submit())

    expect((await screen.findByRole('alert')).textContent).toContain('Looks like this was just added')
    expect(onAdded).not.toHaveBeenCalled()

    post.mockResolvedValueOnce({ data: { id: 't7', description: 'Swiggy dinner' } })
    await user.click(screen.getByRole('button', { name: 'Add it anyway' }))
    await waitFor(() => expect(onAdded).toHaveBeenCalledTimes(1))
    expect(post.mock.calls[0][1]).toMatchObject({ allow_duplicate: false })
    expect(post.mock.calls[1][1]).toMatchObject({ allow_duplicate: true })
  })

  it('lets the user dismiss a flagged duplicate as "already added"', async () => {
    post.mockRejectedValue(axiosError(409, { detail: { code: 'possible_duplicate', message: 'Just added.', existing_id: 'x' } }))
    const { user, onAdded, onClose } = setup()
    await fillValid(user)
    await user.click(submit())

    await user.click(await screen.findByRole('button', { name: /that's the one i just added/i }))
    expect(post).toHaveBeenCalledTimes(1) // nothing extra was saved
    expect(onAdded).toHaveBeenCalledTimes(1) // list refreshes to show the existing one
    expect(onClose).toHaveBeenCalledTimes(1)
  })
})
