import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '../lib/api'
import type { ReviewRequest } from '../lib/reviewRequest'
import type { ExtractionBatch, TransactionExtraction } from '../lib/types'
import { ScreenshotScanner } from './ScreenshotScanner'

vi.mock('../lib/api', () => ({ api: { post: vi.fn() } }))
const post = vi.mocked(api.post)

function item(overrides: Partial<TransactionExtraction> = {}): TransactionExtraction {
  return {
    is_transaction: true,
    amount: 450,
    currency: 'INR',
    direction: 'debit',
    merchant: 'Swiggy',
    datetime: '2026-10-03T10:00:00',
    reference: null,
    category: 'Food',
    confidence: { amount: 0.97, merchant: 0.95, category: 0.9 },
    unreadable_fields: [],
    notes: null,
    ...overrides,
  }
}

function axiosError(status: number, detail: string) {
  return { isAxiosError: true, response: { status, data: { detail } } }
}

const image = () => new File(['x'], 'shot.png', { type: 'image/png' })

function setup() {
  const onReview = vi.fn<(request: ReviewRequest) => void>()
  const onSaved = vi.fn()
  render(<ScreenshotScanner onReview={onReview} onSaved={onSaved} />)
  const input = document.querySelector('input[type=file]') as HTMLInputElement
  return { onReview, onSaved, input, user: userEvent.setup() }
}

beforeEach(() => {
  post.mockReset()
  URL.createObjectURL = vi.fn(() => 'blob:test')
  URL.revokeObjectURL = vi.fn()
})
afterEach(cleanup)

describe('ScreenshotScanner: reading a screenshot', () => {
  it('hands every transaction it read to the review screen, with signs and doubtful fields marked', async () => {
    const batch: ExtractionBatch = {
      notes: null,
      transactions: [
        item(),
        item({ merchant: 'Salary', amount: 55000, direction: 'credit', category: 'Income' }),
        item({ merchant: 'Mystery Store', amount: 120, datetime: null, category: null, unreadable_fields: ['datetime'], confidence: { amount: 0.5, merchant: 0.8, category: 0 } }),
      ],
    }
    post.mockResolvedValue({ data: batch })
    const { onReview, input, user } = setup()

    await user.upload(input, image())

    await waitFor(() => expect(onReview).toHaveBeenCalledTimes(1))
    expect(post.mock.calls[0][0]).toBe('/transactions/extract-batch')
    const request = onReview.mock.calls[0][0]
    expect(request.source).toBe('screenshot')
    expect(request.title).toBe('Review 3 transactions')
    expect(request.imageUrl).toBe('blob:test')
    expect(request.rows.map((r) => r.amount)).toEqual(['-450.00', '55000.00', '-120.00']) // debit negative, credit positive
    expect(request.rows[0].flaggedFields).toEqual([])
    expect(request.rows[2].flaggedFields).toEqual(expect.arrayContaining(['amount', 'date'])) // low confidence + unreadable
    expect(request.rows[2].date).toBe('') // never guessed
  })

  it('says so when the image has nothing financial in it', async () => {
    post.mockResolvedValue({ data: { transactions: [], notes: 'This is a photo of a cat.' } satisfies ExtractionBatch })
    const { onReview, input, user } = setup()

    await user.upload(input, image())

    expect(await screen.findByText('Nothing financial found')).toBeTruthy()
    expect(screen.getByText('This is a photo of a cat.')).toBeTruthy()
    expect(onReview).not.toHaveBeenCalled()
  })
})

describe('ScreenshotScanner: when it cannot read', () => {
  it('explains a server setup problem and does not offer a pointless Retry', async () => {
    post.mockRejectedValue(
      axiosError(503, "Screenshot reading isn't set up on this server yet — an administrator needs to set ANTHROPIC_API_KEY."),
    )
    const { onReview, input, user } = setup()

    await user.upload(input, image())

    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toContain('ANTHROPIC_API_KEY')
    expect(alert.textContent).toContain("isn't available")
    expect(screen.queryByRole('button', { name: 'Retry' })).toBeNull() // retrying can never fix a missing key
    expect(screen.getByRole('button', { name: 'Skip' })).toBeTruthy()
    expect(onReview).not.toHaveBeenCalled()
  })

  it.each([
    [429, 'Screenshot reading is busy right now — wait a minute and try again.'],
    [422, 'Could not read this image right now — please try again.'],
  ])('offers Retry when a retry can help (HTTP %i), and it re-sends the image', async (status, message) => {
    post.mockRejectedValueOnce(axiosError(status, message))
    const { input, user } = setup()
    await user.upload(input, image())

    expect((await screen.findByRole('alert')).textContent).toContain(message)

    post.mockResolvedValueOnce({ data: { transactions: [], notes: null } satisfies ExtractionBatch })
    await user.click(screen.getByRole('button', { name: 'Retry' }))
    await waitFor(() => expect(post).toHaveBeenCalledTimes(2))
  })

  it('tells the user a non-image file was skipped instead of ignoring it', async () => {
    const { input } = setup()

    await userEvent.setup({ applyAccept: false }).upload(input, new File(['%PDF'], 'statement.pdf', { type: 'application/pdf' }))

    expect((await screen.findByRole('alert')).textContent).toContain('statement.pdf (not an image)')
    expect(post).not.toHaveBeenCalled()
  })
})
