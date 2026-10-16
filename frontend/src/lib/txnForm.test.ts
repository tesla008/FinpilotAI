import { describe, expect, it } from 'vitest'
import { apiErrorMessage } from './apiError'
import {
  cleanDescription,
  duplicateFromApi,
  fieldErrorsFromApi,
  latestAllowedDateISO,
  todayISO,
  validateDate,
  validateDescription,
  validateTxnForm,
  type TxnFormValues,
} from './txnForm'

const NOW = new Date(2026, 5, 15, 12, 0, 0) // 15 June 2026, local time

const valid: TxnFormValues = { type: 'expense', amount: '1,200.50', date: '2026-06-15', description: 'Lunch', category_id: '' }

function apiError(status: number, detail: unknown) {
  return { isAxiosError: true, response: { status, data: { detail } } }
}

describe('validateDate', () => {
  it('accepts today and tomorrow (timezone grace)', () => {
    expect(validateDate('2026-06-15', NOW)).toBeNull()
    expect(validateDate('2026-06-16', NOW)).toBeNull()
    expect(latestAllowedDateISO(NOW)).toBe('2026-06-16')
  })

  it.each([
    ['', 'Pick a date.'],
    ['2026-06-17', "Date can't be in the future."],
    ['2999-01-01', "Date can't be in the future."],
    ['1989-12-31', "Date can't be before 1990."],
    ['2026-02-31', 'Enter a valid date.'],
    ['15/06/2026', 'Enter a valid date.'],
  ])('rejects %j', (value, message) => {
    expect(validateDate(value, NOW)).toBe(message)
  })

  it('defaults to the local calendar date', () => {
    expect(todayISO(new Date(2026, 0, 5, 23, 59))).toBe('2026-01-05')
  })
})

describe('description', () => {
  it('trims, collapses whitespace and strips control characters', () => {
    expect(cleanDescription('  padded \n\t lunch\u0000\u0007  ')).toBe('padded lunch')
    expect(cleanDescription('a‮b')).toBe('ab')
  })

  it('keeps unicode and emoji', () => {
    expect(cleanDescription('Café ☕ 日本語 ₹')).toBe('Café ☕ 日本語 ₹')
  })

  it('rejects blank and over-long text', () => {
    expect(validateDescription('   \n')).toBe('Enter a description.')
    expect(validateDescription('x'.repeat(255))).toBeNull()
    expect(validateDescription('x'.repeat(256))).toBe('Description can be at most 255 characters.')
  })
})

describe('validateTxnForm', () => {
  it('builds a negative amount for an expense and a positive one for income', () => {
    expect(validateTxnForm(valid, NOW).payload).toEqual({
      date: '2026-06-15',
      description: 'Lunch',
      amount_minor: -120050,
      category_id: null,
    })
    expect(validateTxnForm({ ...valid, type: 'income', category_id: 'abc' }, NOW).payload?.amount_minor).toBe(120050)
    expect(validateTxnForm({ ...valid, type: 'income', category_id: 'abc' }, NOW).payload?.category_id).toBe('abc')
  })

  it('reports every invalid field at once and builds no payload', () => {
    const { errors, payload } = validateTxnForm({ ...valid, amount: 'abc', date: '', description: '  ' }, NOW)
    expect(payload).toBeNull()
    expect(Object.keys(errors).sort()).toEqual(['amount', 'date', 'description'])
  })

  it('sends the cleaned description', () => {
    expect(validateTxnForm({ ...valid, description: '  Tea \n shop ' }, NOW).payload?.description).toBe('Tea shop')
  })
})

describe('reading API errors', () => {
  it('maps a 422 onto form fields and strips the pydantic prefix', () => {
    const err = apiError(422, [
      { loc: ['body', 'amount_minor'], msg: "Value error, Amount can't be zero." },
      { loc: ['body', 'category_id'], msg: "That category doesn't exist." },
    ])
    expect(fieldErrorsFromApi(err)).toEqual({
      fields: { amount: "Amount can't be zero.", category_id: "That category doesn't exist." },
      general: null,
    })
  })

  it('puts errors it cannot place on a field into `general`', () => {
    expect(fieldErrorsFromApi(apiError(422, [{ loc: ['body'], msg: 'Value error, Something odd.' }]))).toEqual({
      fields: {},
      general: 'Something odd.',
    })
    expect(fieldErrorsFromApi(apiError(500, 'boom'))).toEqual({ fields: {}, general: null })
  })

  it('recognises the duplicate conflict', () => {
    const err = apiError(409, { code: 'possible_duplicate', message: 'Just added.', existing_id: 'x1' })
    expect(duplicateFromApi(err)).toEqual({ message: 'Just added.', existingId: 'x1' })
    expect(duplicateFromApi(apiError(409, 'something else'))).toBeNull()
    expect(duplicateFromApi(apiError(422, []))).toBeNull()
  })

  it('apiErrorMessage handles strings, structured details, validation lists and no response', () => {
    expect(apiErrorMessage(apiError(500, "Couldn't save the transaction."))).toBe("Couldn't save the transaction.")
    expect(apiErrorMessage(apiError(409, { code: 'x', message: 'Already there.' }))).toBe('Already there.')
    expect(
      apiErrorMessage(apiError(422, [{ loc: ['body', 'rows', 2, 'date'], msg: "Value error, Date can't be in the future." }])),
    ).toBe("Selected row 3: Date: Date can't be in the future.")
    expect(apiErrorMessage({ isAxiosError: true, code: 'ERR_NETWORK' })).toMatch(/Network error/)
    expect(apiErrorMessage({ isAxiosError: true, code: 'ECONNABORTED' })).toMatch(/timed out/)
    expect(apiErrorMessage(apiError(429, null))).toMatch(/Too many requests/)
  })
})
