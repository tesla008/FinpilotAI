// Mirrors backend app/core/validation.py so a bad amount is caught in the form
// *and* by the API. Everything is integer arithmetic on minor units (paise);
// no floating point ever touches money.

// transactions.amount_minor is a 32-bit INTEGER column, so the cap must stay
// at or below 2,147,483,647 paise. Keep in sync with the backend constant.
export const MAX_AMOUNT_MINOR = 2_000_000_000

export type MoneyResult = { ok: true; minor: number } | { ok: false; error: string }

// Western (1,200,000) or Indian (12,00,000) thousands grouping, or none.
const GROUPED = String.raw`(?:\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})+,\d{3}|\d+)`
const AMOUNT_RE = new RegExp(String.raw`^([+-]?)(${GROUPED})(?:\.(\d+))?$`)
const CURRENCY_PREFIX_RE = /^(?:rs\.?|inr|[₹$€£])\s*/i
const MAX_WHOLE_DIGITS = 12 // keeps whole * 100 far inside Number.MAX_SAFE_INTEGER

export function formatMaxAmount(): string {
  return (MAX_AMOUNT_MINOR / 100).toLocaleString('en-IN')
}

/** Formats minor units for display, e.g. 120050 -> "₹1,200.50". */
export function formatMinor(minor: number): string {
  const abs = Math.abs(minor)
  return `₹${(abs / 100).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

/**
 * Parses text typed by a user, such as "1,200.50" or "₹ 450", into signed
 * minor units. `allowSign: false` is for form fields where direction comes
 * from a separate Expense/Income choice.
 */
export function parseMoney(input: string, { allowSign }: { allowSign: boolean }): MoneyResult {
  let text = input.trim()
  if (!text) return { ok: false, error: 'Enter an amount.' }

  let sign = ''
  if (text[0] === '+' || text[0] === '-') {
    if (!allowSign) {
      return { ok: false, error: 'Enter the amount without a minus sign — choose Expense or Income instead.' }
    }
    sign = text[0]
    text = text.slice(1).trimStart()
  }
  text = text.replace(CURRENCY_PREFIX_RE, '').replace(/[\s ]/g, '')

  const match = AMOUNT_RE.exec(text)
  if (!match) return { ok: false, error: 'Enter a valid amount, like 1,200.50.' }

  const [, , whole, fraction] = match
  if (fraction !== undefined && fraction.length > 2) {
    return { ok: false, error: 'An amount can have at most 2 decimal places.' }
  }
  const wholeDigits = whole.replace(/,/g, '')
  if (wholeDigits.length > MAX_WHOLE_DIGITS) {
    return { ok: false, error: `Amount can't be more than ₹${formatMaxAmount()}.` }
  }

  const magnitude = Number(wholeDigits) * 100 + Number((fraction ?? '').padEnd(2, '0'))
  if (magnitude === 0) return { ok: false, error: "Amount can't be zero." }
  if (magnitude > MAX_AMOUNT_MINOR) return { ok: false, error: `Amount can't be more than ₹${formatMaxAmount()}.` }

  return { ok: true, minor: sign === '-' ? -magnitude : magnitude }
}
