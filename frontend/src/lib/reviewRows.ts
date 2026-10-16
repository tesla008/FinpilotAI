import type { BulkRowPayload, ExtractionBatch, ReviewRowResponse, TransactionExtraction } from './types'
import { LOW_CONFIDENCE_THRESHOLD } from './extractionFields'
import { parseMoney } from './money'
import { cleanDescription, validateDate, validateDescription } from './txnForm'

export type DuplicateKind = 'existing' | 'in_file' | null

/** One editable row in the shared review table. Amount is a signed string in
 * major units (negative = money out, positive = money in) so it can be typed
 * into freely; it's only converted to minor units when saving. */
export interface ReviewRowDraft {
  key: string
  include: boolean
  date: string // yyyy-mm-dd
  description: string
  amount: string
  category: string
  categoryEdited: boolean
  duplicate: DuplicateKind
  // Set when a field came from a low-confidence or unreadable read (screenshots).
  flaggedFields: ('amount' | 'description' | 'date' | 'category')[]
  confidence: number | null
}

let counter = 0
function nextKey(prefix: string) {
  counter += 1
  return `${prefix}-${counter}`
}

export function minorToAmountString(minor: number): string {
  return (minor / 100).toFixed(2)
}

/** Signed minor units for an amount typed in the table ("-1,200.50"), or null
 * if it isn't a valid, non-zero amount within the limit. */
export function amountStringToMinor(text: string): number | null {
  const result = parseMoney(text, { allowSign: true })
  return result.ok ? result.minor : null
}

export function rowsFromCsvReview(rows: ReviewRowResponse[]): ReviewRowDraft[] {
  return rows.map((row) => ({
    key: nextKey('csv'),
    // A flagged duplicate starts unticked: it's only imported if the user opts in.
    include: row.duplicate === null,
    date: row.date,
    description: row.description,
    amount: minorToAmountString(row.amount_minor),
    category: row.category ?? '',
    categoryEdited: false,
    duplicate: row.duplicate,
    flaggedFields: [],
    confidence: row.confidence,
  }))
}

function flaggedFor(item: TransactionExtraction): ReviewRowDraft['flaggedFields'] {
  const flagged: ReviewRowDraft['flaggedFields'] = []
  const unreadable = new Set(item.unreadable_fields)
  if (unreadable.has('amount') || item.confidence.amount < LOW_CONFIDENCE_THRESHOLD || item.amount == null) flagged.push('amount')
  if (unreadable.has('merchant') || item.confidence.merchant < LOW_CONFIDENCE_THRESHOLD || !item.merchant) flagged.push('description')
  if (unreadable.has('datetime') || unreadable.has('date') || !item.datetime) flagged.push('date')
  if (unreadable.has('category') || (item.category && item.confidence.category < LOW_CONFIDENCE_THRESHOLD)) flagged.push('category')
  return flagged
}

export function rowsFromExtraction(batch: ExtractionBatch): ReviewRowDraft[] {
  return batch.transactions.map((item) => {
    // The model reports a positive amount plus a direction; the table works in signed amounts.
    const sign = item.direction === 'credit' ? 1 : -1
    return {
      key: nextKey('shot'),
      include: true,
      date: item.datetime ? item.datetime.slice(0, 10) : '',
      description: item.merchant ?? '',
      amount: item.amount != null ? (sign * item.amount).toFixed(2) : '',
      category: item.category ?? '',
      categoryEdited: false,
      duplicate: null,
      flaggedFields: flaggedFor(item),
      confidence: item.confidence.category,
    }
  })
}

/** Reasons an *included* row can't be saved yet. Empty array = ready. */
export function rowProblems(row: ReviewRowDraft): string[] {
  const problems: string[] = []
  if (validateDate(row.date) !== null) problems.push('date')
  if (validateDescription(row.description) !== null) problems.push('description')
  if (amountStringToMinor(row.amount) === null) problems.push('amount')
  return problems
}

export function toBulkPayload(row: ReviewRowDraft): BulkRowPayload {
  return {
    date: row.date,
    description: cleanDescription(row.description),
    amount_minor: amountStringToMinor(row.amount) ?? 0,
    category: row.category || null,
    category_edited: row.categoryEdited,
    // Ticking a flagged duplicate is the user explicitly choosing to import it.
    allow_duplicate: row.duplicate !== null,
  }
}
