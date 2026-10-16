import type { AxiosError } from 'axios'
import { parseMoney } from './money'

// --- shared rules (mirror backend app/core/validation.py) -----------------------

export const MAX_DESCRIPTION_LENGTH = 255
export const EARLIEST_TXN_DATE = '1990-01-01'

function pad(n: number): string {
  return String(n).padStart(2, '0')
}

function localISO(d: Date): string {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

export function todayISO(now: Date = new Date()): string {
  return localISO(now)
}

/** Today plus a day of grace: the server judges "today" in UTC, and a user
 * ahead of UTC (e.g. India after midnight) is legitimately a date ahead. */
export function latestAllowedDateISO(now: Date = new Date()): string {
  const tomorrow = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1)
  return localISO(tomorrow)
}

export function validateDate(value: string, now: Date = new Date()): string | null {
  if (!value) return 'Pick a date.'
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value)
  if (!match) return 'Enter a valid date.'
  const [, y, m, d] = match.map(Number)
  const parsed = new Date(y, m - 1, d)
  if (parsed.getFullYear() !== y || parsed.getMonth() !== m - 1 || parsed.getDate() !== d) return 'Enter a valid date.'
  if (value > latestAllowedDateISO(now)) return "Date can't be in the future."
  if (value < EARLIEST_TXN_DATE) return `Date can't be before ${EARLIEST_TXN_DATE.slice(0, 4)}.`
  return null
}

/** Same normalisation the server applies: control characters removed (tab and
 * newline become spaces), whitespace collapsed, trimmed. */
export function cleanDescription(text: string): string {
  // eslint-disable-next-line no-control-regex -- stripping control characters is the point
  const BIDI_AND_CONTROLS = new RegExp('[\\u0000-\\u001f\\u007f-\\u009f\\u202a-\\u202e\\u2066-\\u2069]', 'g')
  const LINE_BREAKS = new RegExp('[\\t\\n\\r\\u2028\\u2029]', 'g')
  const spaced = text.replace(LINE_BREAKS, ' ')
  return spaced.replace(BIDI_AND_CONTROLS, '').replace(/\s+/g, ' ').trim()
}

export function validateDescription(text: string): string | null {
  const cleaned = cleanDescription(text)
  if (!cleaned) return 'Enter a description.'
  if ([...cleaned].length > MAX_DESCRIPTION_LENGTH) return `Description can be at most ${MAX_DESCRIPTION_LENGTH} characters.`
  return null
}

// --- the add-expense form ------------------------------------------------------

export type TxnType = 'expense' | 'income'
export type TxnField = 'amount' | 'date' | 'description' | 'category_id'
export type FieldErrors = Partial<Record<TxnField, string>>

export interface TxnFormValues {
  type: TxnType
  amount: string
  date: string
  description: string
  category_id: string
}

export interface CreatePayload {
  date: string
  description: string
  amount_minor: number // signed: negative = money out
  category_id: string | null
}

export const FIELD_ORDER: TxnField[] = ['amount', 'date', 'description', 'category_id']

export function validateTxnForm(
  values: TxnFormValues,
  now: Date = new Date(),
): { errors: FieldErrors; payload: CreatePayload | null } {
  const errors: FieldErrors = {}

  const money = parseMoney(values.amount, { allowSign: false })
  if (!money.ok) errors.amount = money.error

  const dateError = validateDate(values.date, now)
  if (dateError) errors.date = dateError

  const descriptionError = validateDescription(values.description)
  if (descriptionError) errors.description = descriptionError

  if (Object.keys(errors).length > 0 || !money.ok) return { errors, payload: null }

  return {
    errors,
    payload: {
      date: values.date,
      description: cleanDescription(values.description),
      amount_minor: values.type === 'expense' ? -money.minor : money.minor,
      category_id: values.category_id || null,
    },
  }
}

// --- reading API errors ---------------------------------------------------------

interface ValidationItem {
  loc?: (string | number)[]
  msg?: string
}

/** Pydantic prefixes custom validator messages with "Value error, ". */
export function cleanApiMessage(message: string): string {
  return message.replace(/^Value error, /, '')
}

/** Maps a FastAPI 422 onto the form's fields. Anything that can't be placed
 * on a field is returned as `general`. */
export function fieldErrorsFromApi(err: unknown): { fields: FieldErrors; general: string | null } {
  const res = (err as AxiosError<{ detail?: unknown }>)?.response
  const detail = res?.data?.detail
  const fields: FieldErrors = {}
  let general: string | null = null

  if (res?.status === 422 && Array.isArray(detail)) {
    for (const item of detail as ValidationItem[]) {
      const last = item.loc?.[item.loc.length - 1]
      const message = cleanApiMessage(item.msg ?? 'Invalid value.')
      const field: TxnField | null =
        last === 'amount' || last === 'amount_minor' ? 'amount' : last === 'date' || last === 'description' || last === 'category_id' ? last : null
      if (field) fields[field] ??= message
      else general ??= message
    }
  }
  return { fields, general }
}

export interface DuplicateConflict {
  message: string
  existingId: string | null
}

export function duplicateFromApi(err: unknown): DuplicateConflict | null {
  const res = (err as AxiosError<{ detail?: unknown }>)?.response
  const detail = res?.data?.detail as { code?: string; message?: string; existing_id?: string } | undefined
  if (res?.status === 409 && detail && typeof detail === 'object' && detail.code === 'possible_duplicate') {
    return { message: detail.message ?? 'An identical transaction was just added.', existingId: detail.existing_id ?? null }
  }
  return null
}

export function isTimeout(err: unknown): boolean {
  const code = (err as AxiosError)?.code
  return code === 'ECONNABORTED' || code === 'ETIMEDOUT'
}

export function hasNoResponse(err: unknown): boolean {
  const e = err as AxiosError
  return Boolean(e?.isAxiosError) && !e.response
}
