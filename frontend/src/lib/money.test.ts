import { describe, expect, it } from 'vitest'
import { MAX_AMOUNT_MINOR, formatMinor, parseMoney } from './money'

const unsigned = (text: string) => parseMoney(text, { allowSign: false })
const signed = (text: string) => parseMoney(text, { allowSign: true })

describe('parseMoney', () => {
  it.each([
    ['1,200.50', 120050],
    ['1200.5', 120050],
    ['450', 45000],
    ['₹ 450', 45000],
    ['Rs. 99.99', 9999],
    ['12,00,000', 120000000], // Indian grouping
    ['1,200,000', 120000000], // western grouping
    ['  75  ', 7500],
    ['0.07', 7],
    ['20000000', MAX_AMOUNT_MINOR], // the maximum itself
  ])('accepts %s', (text, minor) => {
    expect(unsigned(text)).toEqual({ ok: true, minor })
  })

  it('never drifts the way floating point does', () => {
    // 1.15 * 100 === 114.99999999999999 and 0.57 * 100 === 56.99999999999999 in JS
    expect(unsigned('1.15')).toEqual({ ok: true, minor: 115 })
    expect(unsigned('0.57')).toEqual({ ok: true, minor: 57 })
    expect(unsigned('19.99')).toEqual({ ok: true, minor: 1999 })
  })

  it.each([
    ['', 'Enter an amount.'],
    ['   ', 'Enter an amount.'],
    ['abc', 'Enter a valid amount, like 1,200.50.'],
    ['NaN', 'Enter a valid amount, like 1,200.50.'],
    ['Infinity', 'Enter a valid amount, like 1,200.50.'],
    ['1e5', 'Enter a valid amount, like 1,200.50.'],
    ['1,2,3', 'Enter a valid amount, like 1,200.50.'],
    ['12.3.4', 'Enter a valid amount, like 1,200.50.'],
    ['1.005', 'An amount can have at most 2 decimal places.'],
    ['0', "Amount can't be zero."],
    ['0.00', "Amount can't be zero."],
  ])('rejects %j', (text, error) => {
    expect(unsigned(text)).toEqual({ ok: false, error })
  })

  it('rejects anything above the maximum, however it is written', () => {
    expect(unsigned('20000000.01').ok).toBe(false)
    expect(unsigned('21,474,836.48').ok).toBe(false)
    expect(unsigned('99999999999999999999').ok).toBe(false)
  })

  it('refuses a minus sign on form fields, where direction comes from Expense/Income', () => {
    const result = unsigned('-5')
    expect(result.ok).toBe(false)
    expect(!result.ok && result.error).toMatch(/Expense or Income/)
    expect(unsigned('+5').ok).toBe(false)
  })

  it('allows a sign where the amount carries its own direction', () => {
    expect(signed('-1,200.50')).toEqual({ ok: true, minor: -120050 })
    expect(signed('+500')).toEqual({ ok: true, minor: 50000 })
    expect(signed('-0').ok).toBe(false)
  })
})

describe('formatMinor', () => {
  it('formats with Indian grouping and two decimals, ignoring sign', () => {
    expect(formatMinor(120050)).toBe('₹1,200.50')
    expect(formatMinor(-120050)).toBe('₹1,200.50')
    expect(formatMinor(12000000)).toBe('₹1,20,000.00')
    expect(formatMinor(5)).toBe('₹0.05')
  })
})
