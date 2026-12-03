import type { AxiosError } from 'axios'

interface FastApiValidationItem {
  loc?: (string | number)[]
  msg?: string
}

const FIELD_LABELS: Record<string, string> = {
  amount: 'Amount',
  amount_minor: 'Amount',
  date: 'Date',
  description: 'Description',
  category_id: 'Category',
  category: 'Category',
}

/** Pydantic prefixes custom validator messages with "Value error, ". */
function clean(message: string): string {
  return message.replace(/^Value error, /, '')
}

/** Turns whatever the API (or the network) threw into one sentence a user
 * can act on. FastAPI sends `detail` as a string for our own errors, as an
 * object ({code, message}) for structured conflicts, and as a list of
 * {loc, msg} for request-validation (422) errors. */
export function apiErrorMessage(err: unknown, fallback = 'Something went wrong. Please try again.'): string {
  const axiosErr = err as AxiosError<{ detail?: unknown }> | undefined
  const res = axiosErr?.response

  if (!res) {
    if (axiosErr?.code === 'ECONNABORTED' || axiosErr?.code === 'ETIMEDOUT') {
      return 'The request timed out. Check your connection and try again.'
    }
    return axiosErr && 'isAxiosError' in axiosErr ? 'Network error — check your connection and try again.' : fallback
  }
  if (res.status === 413) return 'That file is too large.'

  const detail = res.data?.detail
  if (typeof detail === 'string' && detail) return detail // the server's own wording is more useful than ours
  // With no message of its own, these come from Netlify's proxy while the
  // backend is asleep or restarting.
  if (res.status === 502 || res.status === 503 || res.status === 504) {
    return 'The server is waking up or restarting. Please try again in a moment.'
  }
  if (res.status === 429) return 'Too many requests right now — please wait a moment and try again.'
  if (detail && typeof detail === 'object' && !Array.isArray(detail)) {
    const message = (detail as { message?: unknown }).message
    if (typeof message === 'string' && message) return message
  }
  if (Array.isArray(detail) && detail.length > 0) {
    const first = detail[0] as FastApiValidationItem
    const loc = first.loc ?? []
    const rowAt = loc.indexOf('rows')
    const rowPrefix = rowAt >= 0 && typeof loc[rowAt + 1] === 'number' ? `Selected row ${(loc[rowAt + 1] as number) + 1}: ` : ''
    const fieldName = [...loc].reverse().find((part): part is string => typeof part === 'string' && part in FIELD_LABELS)
    const label = fieldName ? `${FIELD_LABELS[fieldName]}: ` : ''
    return `${rowPrefix}${label}${clean(first.msg ?? fallback)}`
  }
  if (res.status >= 500) return 'The server had a problem. Please try again in a moment.'
  return fallback
}
