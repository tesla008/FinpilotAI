import { act, cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '../lib/api'
import { TransactionsPage } from './TransactionsPage'
import type { Transaction } from '../lib/types'

vi.mock('../lib/api', () => ({
  api: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn(), defaults: { baseURL: '' } },
}))

const get = vi.mocked(api.get)
const post = vi.mocked(api.post)
const del = vi.mocked(api.delete)

const categories = [
  { id: 'cat-food', name: 'Food', is_system: true },
  { id: 'cat-other', name: 'Other', is_system: true },
]

function txn(id: string, description: string, amount_minor = -10000): Transaction {
  return { id, date: '2026-10-01', description, amount_minor, category_id: null, category_name: null, category_confirmed: false, source: 'manual' }
}

function axiosError(status: number | null, detail?: unknown, code?: string) {
  return { isAxiosError: true, code, response: status === null ? undefined : { status, data: { detail } } }
}

const transactionGets = () => get.mock.calls.filter(([url]) => url === '/transactions').length

function routeGets(transactions: () => Promise<{ data: Transaction[] }>) {
  get.mockImplementation(((url: string) =>
    url === '/categories' ? Promise.resolve({ data: categories }) : transactions()) as typeof api.get)
}

async function openForm(user: ReturnType<typeof userEvent.setup>) {
  render(
    <MemoryRouter initialEntries={['/transactions?openAdd=1']}>
      <TransactionsPage />
    </MemoryRouter>,
  )
  await screen.findByRole('form', { name: 'Add a transaction' })
  return user
}

async function fillAndSubmit(user: ReturnType<typeof userEvent.setup>, desc: string) {
  await user.type(screen.getByLabelText('Amount (₹)'), '250')
  await user.type(screen.getByLabelText('Description'), desc)
  await user.click(screen.getByRole('button', { name: 'Add expense' }))
}

beforeEach(() => {
  get.mockReset()
  post.mockReset()
  del.mockReset()
})
afterEach(cleanup)

describe('TransactionsPage: adding an expense', () => {
  it('refreshes the list after a successful add', async () => {
    let rows = [txn('1', 'Existing coffee')]
    routeGets(() => Promise.resolve({ data: rows }))
    post.mockImplementation(async () => {
      rows = [txn('2', 'Brand new chai'), ...rows]
      return { data: txn('2', 'Brand new chai') }
    })
    const user = await openForm(userEvent.setup())
    await waitFor(() => expect(screen.getAllByText('Existing coffee').length).toBeGreaterThan(0))

    await fillAndSubmit(user, 'Brand new chai')

    await waitFor(() => expect(screen.getAllByText('Brand new chai').length).toBeGreaterThan(0))
    expect(screen.getAllByText('Existing coffee').length).toBeGreaterThan(0)
    expect(within(screen.getByRole('status')).getByText(/₹250.00/)).toBeTruthy()
  })

  it('leaves the list untouched, and does not refetch, when the add fails', async () => {
    routeGets(() => Promise.resolve({ data: [txn('1', 'Existing coffee')] }))
    post.mockRejectedValue(axiosError(500, "Couldn't save the transaction. Nothing was changed — please try again."))
    const user = await openForm(userEvent.setup())
    await waitFor(() => expect(screen.getAllByText('Existing coffee').length).toBeGreaterThan(0))
    const fetchesBefore = transactionGets()

    await fillAndSubmit(user, 'Will not be saved')

    expect((await screen.findByRole('alert')).textContent).toContain("Couldn't save the transaction")
    expect(transactionGets()).toBe(fetchesBefore) // nothing changed, so nothing to refresh
    expect(screen.queryByText('Will not be saved', { selector: 'td, p, span' })).toBeNull()
    expect(screen.getAllByText('Existing coffee').length).toBeGreaterThan(0)
    expect((screen.getByLabelText('Description') as HTMLInputElement).value).toBe('Will not be saved') // user's input kept
  })

  it('never lets a slow, stale list response overwrite the refresh that follows an add', async () => {
    let releaseStale: (value: { data: Transaction[] }) => void = () => {}
    let call = 0
    routeGets(() => {
      call += 1
      if (call === 1) return new Promise((resolve) => (releaseStale = resolve)) // the initial load: slow
      return Promise.resolve({ data: [txn('2', 'Fresh after add')] }) // the refresh after the add: fast
    })
    post.mockResolvedValue({ data: txn('2', 'Fresh after add') })
    const user = await openForm(userEvent.setup())
    await waitFor(() => expect(call).toBe(1)) // initial load is now in flight

    await fillAndSubmit(user, 'Fresh after add')
    await waitFor(() => expect(screen.getAllByText('Fresh after add').length).toBeGreaterThan(0))

    await act(async () => releaseStale({ data: [txn('1', 'Stale old list')] })) // arrives last
    expect(screen.queryAllByText('Stale old list')).toHaveLength(0)
    expect(screen.getAllByText('Fresh after add').length).toBeGreaterThan(0)
  })
})

describe('TransactionsPage: editing a category', () => {
  it('sends null, not an empty string, when "Uncategorized" is chosen', async () => {
    routeGets(() => Promise.resolve({ data: [{ ...txn('1', 'Has a category'), category_id: 'cat-food', category_name: 'Food' }] }))
    const patch = vi.mocked(api.patch)
    patch.mockReset()
    patch.mockResolvedValue({ data: {} })
    render(
      <MemoryRouter initialEntries={['/transactions']}>
        <TransactionsPage />
      </MemoryRouter>,
    )
    await waitFor(() => expect(screen.getAllByText('Has a category').length).toBeGreaterThan(0))

    const rowSelect = screen.getAllByRole('combobox').find((el) => (el as HTMLSelectElement).value === 'cat-food') as HTMLSelectElement
    await userEvent.setup().selectOptions(rowSelect, 'Uncategorized')

    await waitFor(() => expect(patch).toHaveBeenCalledTimes(1))
    expect(patch).toHaveBeenCalledWith('/transactions/1', { category_id: null })
  })
})

describe('TransactionsPage: failures are visible, never silent', () => {
  it('shows an error with a working retry when the list cannot be loaded', async () => {
    let fail = true
    routeGets(() => (fail ? Promise.reject(axiosError(null, undefined, 'ERR_NETWORK')) : Promise.resolve({ data: [txn('1', 'Back online')] })))
    render(
      <MemoryRouter initialEntries={['/transactions']}>
        <TransactionsPage />
      </MemoryRouter>,
    )

    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toMatch(/Network error/)

    fail = false
    await userEvent.setup().click(within(alert).getByRole('button', { name: 'Try again' }))
    await waitFor(() => expect(screen.getAllByText('Back online').length).toBeGreaterThan(0))
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('shows an error instead of an unhandled rejection when a delete fails', async () => {
    routeGets(() => Promise.resolve({ data: [txn('1', 'Keep me')] }))
    del.mockRejectedValue(axiosError(500, "Couldn't delete the transaction. Nothing was changed — please try again."))
    const unhandled: unknown[] = []
    const onUnhandled = (e: PromiseRejectionEvent) => unhandled.push(e.reason)
    window.addEventListener('unhandledrejection', onUnhandled)

    render(
      <MemoryRouter initialEntries={['/transactions']}>
        <TransactionsPage />
      </MemoryRouter>,
    )
    await waitFor(() => expect(screen.getAllByText('Keep me').length).toBeGreaterThan(0))
    await userEvent.setup().click(screen.getAllByRole('button', { name: /delete/i })[0])

    expect((await screen.findByRole('alert')).textContent).toContain("Couldn't delete the transaction")
    expect(screen.getAllByText('Keep me').length).toBeGreaterThan(0)
    window.removeEventListener('unhandledrejection', onUnhandled)
    expect(unhandled).toEqual([])
  })
})
