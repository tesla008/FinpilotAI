import { useMemo, useState, type ReactNode } from 'react'
import { CategoryPillSelect } from './CategoryPillSelect'
import { ConfidenceBar } from './ConfidenceBar'
import { amountStringToMinor, rowProblems, type ReviewRowDraft } from '../lib/reviewRows'
import type { Category } from '../lib/types'

const PAGE_SIZE = 100

interface TransactionReviewTableProps {
  title: string
  subtitle?: ReactNode
  rows: ReviewRowDraft[]
  onRowsChange: (rows: ReviewRowDraft[]) => void
  categories: Category[]
  confirming: boolean
  error: string | null
  onConfirm: () => void
  onCancel: () => void
  /** Extra controls next to the title, e.g. "Change columns". */
  headerActions?: ReactNode
  /** Informational line above the table, e.g. "3 rows couldn't be read". */
  notice?: ReactNode
}

const DUPLICATE_LABEL = {
  existing: 'Already in your account',
  in_file: 'Repeats an earlier row in this upload',
} as const

// The app's global `* { border-color }` rule (index.css) is unlayered, so it
// beats Tailwind's border-color utilities — the invalid outline therefore has
// to be an inline style, and focus is a ring (box-shadow) rather than a border.
const fieldProps = (invalid: boolean) => ({
  className: 'w-full min-w-0 rounded-md border bg-canvas px-2.5 py-2 text-sm outline-none focus:ring-2 focus:ring-primary/30',
  style: invalid ? { borderColor: 'var(--color-overspend)' } : undefined,
})

/**
 * The one review-and-confirm screen both import paths end on: CSV rows and
 * screenshot-extracted rows are edited here, duplicates are flagged (and
 * unticked) rather than silently dropped, and nothing is saved until the
 * user confirms.
 */
export function TransactionReviewTable({
  title,
  subtitle,
  rows,
  onRowsChange,
  categories,
  confirming,
  error,
  onConfirm,
  onCancel,
  headerActions,
  notice,
}: TransactionReviewTableProps) {
  const [visibleCount, setVisibleCount] = useState(PAGE_SIZE)

  const stats = useMemo(() => {
    const included = rows.filter((r) => r.include)
    return {
      included: included.length,
      duplicates: rows.filter((r) => r.duplicate !== null).length,
      needFixing: included.filter((r) => rowProblems(r).length > 0).length,
      anyFlagged: rows.some((r) => r.flaggedFields.length > 0),
    }
  }, [rows])

  function updateRow(key: string, patch: Partial<ReviewRowDraft>) {
    onRowsChange(rows.map((r) => (r.key === key ? { ...r, ...patch } : r)))
  }

  function removeRow(key: string) {
    onRowsChange(rows.filter((r) => r.key !== key))
  }

  function setAll(include: boolean) {
    onRowsChange(rows.map((r) => ({ ...r, include })))
  }

  const canConfirm = !confirming && stats.included > 0 && stats.needFixing === 0
  const visibleRows = rows.slice(0, visibleCount)

  return (
    <div className="card-lifted p-5 sm:p-8">
      <div className="mb-5 flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="font-heading text-h4 font-semibold text-heading">{title}</h2>
          {subtitle && <div className="mt-0.5 text-xs text-muted">{subtitle}</div>}
        </div>
        {headerActions}
      </div>

      {notice && <div className="mb-4 rounded-lg bg-warning-soft px-3.5 py-2.5 text-xs text-warning-ink">{notice}</div>}

      <div className="mb-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted">
        <span>
          <strong className="text-heading">{stats.included}</strong> of {rows.length} selected
        </span>
        {stats.duplicates > 0 && (
          <span className="font-semibold text-warning-ink">
            {stats.duplicates} possible duplicate{stats.duplicates === 1 ? '' : 's'} flagged
          </span>
        )}
        {stats.needFixing > 0 && (
          <span className="font-semibold text-overspend">
            {stats.needFixing} need{stats.needFixing === 1 ? 's' : ''} fixing
          </span>
        )}
        <span className="ml-auto flex gap-3">
          <button type="button" onClick={() => setAll(true)} className="font-semibold text-primary hover:underline">
            Select all
          </button>
          <button type="button" onClick={() => setAll(false)} className="font-semibold text-primary hover:underline">
            Select none
          </button>
        </span>
      </div>

      <div
        className="hidden grid-cols-[28px_140px_minmax(0,1fr)_120px_250px_28px] gap-2 border-b border-hairline px-1 pb-2 text-xs text-muted xl:grid"
        aria-hidden="true"
      >
        <span />
        <span>Date</span>
        <span>Description</span>
        <span className="text-right">Amount (− out, + in)</span>
        <span>Category</span>
        <span />
      </div>

      <div className="max-h-[60vh] overflow-y-auto">
        {visibleRows.map((row) => {
          const problems = row.include ? rowProblems(row) : []
          const bad = (field: 'date' | 'description' | 'amount') => problems.includes(field)
          const flagged = (field: 'date' | 'description' | 'amount' | 'category') => row.flaggedFields.includes(field)
          const minor = amountStringToMinor(row.amount)
          const amountField = fieldProps(bad('amount') || flagged('amount'))

          return (
            <div
              key={row.key}
              className={`grid grid-cols-[28px_minmax(0,1fr)_28px] items-start gap-2 border-b border-hairline/70 px-1 py-3 xl:grid-cols-[28px_140px_minmax(0,1fr)_120px_250px_28px] xl:items-center ${
                row.include ? '' : 'opacity-55'
              }`}
            >
              <input
                type="checkbox"
                checked={row.include}
                onChange={(e) => updateRow(row.key, { include: e.target.checked })}
                aria-label={`Include ${row.description || 'this row'}`}
                className="mt-2.5 h-4 w-4 accent-primary xl:mt-0"
              />

              {/* Below sm the fields stack in one column; from sm to xl they sit in a two-column block (date | amount, then description and category full width); at xl they become cells of the single-line row grid. */}
              <div className="col-start-2 row-start-1 grid min-w-0 grid-cols-1 gap-2 sm:grid-cols-2 xl:contents">
                <label className="order-1 min-w-0 xl:order-none">
                  <span className="mb-1 block text-[11px] text-muted xl:hidden">Date</span>
                  <input
                    type="date"
                    value={row.date}
                    onChange={(e) => updateRow(row.key, { date: e.target.value })}
                    aria-label="Date"
                    aria-invalid={bad('date')}
                    {...fieldProps(bad('date') || flagged('date'))}
                  />
                </label>

                <div className="order-3 min-w-0 sm:col-span-2 xl:order-none xl:col-span-1">
                  <label>
                    <span className="mb-1 block text-[11px] text-muted xl:hidden">Description</span>
                    <input
                      value={row.description}
                      maxLength={255}
                      onChange={(e) => updateRow(row.key, { description: e.target.value })}
                      aria-label="Description"
                      aria-invalid={bad('description')}
                      placeholder="e.g. Swiggy"
                      {...fieldProps(bad('description') || flagged('description'))}
                    />
                  </label>
                  {row.duplicate && (
                    <div className="mt-1 text-[11px] font-semibold text-warning-ink">
                      ⚠ {DUPLICATE_LABEL[row.duplicate]} — tick to import anyway
                    </div>
                  )}
                </div>

                <label className="order-2 min-w-0 xl:order-none">
                  <span className="mb-1 block text-[11px] text-muted xl:hidden">Amount (− out, + in)</span>
                  <input
                    type="text"
                    inputMode="decimal"
                    value={row.amount}
                    onChange={(e) => updateRow(row.key, { amount: e.target.value })}
                    aria-label="Amount, negative for money out"
                    aria-invalid={bad('amount')}
                    placeholder="-0.00"
                    className={`${amountField.className} text-right tabular-nums`}
                    style={{ ...amountField.style, color: minor !== null && minor > 0 ? 'var(--color-positive-ink)' : undefined }}
                  />
                </label>

                <div className="order-4 flex min-w-0 flex-wrap items-center gap-2 sm:col-span-2 xl:order-none xl:col-span-1 xl:flex-nowrap">
                  <CategoryPillSelect
                    categories={categories}
                    value={row.category || null}
                    onChange={(name) => updateRow(row.key, { category: name, categoryEdited: true })}
                  />
                  {row.confidence != null && !row.categoryEdited && <ConfidenceBar value={row.confidence} />}
                </div>
              </div>

              <button
                type="button"
                onClick={() => removeRow(row.key)}
                aria-label={`Remove ${row.description || 'row'}`}
                className="col-start-3 row-start-1 mt-1.5 flex h-6 w-6 items-center justify-center rounded text-muted hover:bg-hairline hover:text-heading xl:col-start-auto xl:row-start-auto xl:mt-0"
              >
                ×
              </button>
            </div>
          )
        })}
      </div>

      {rows.length > visibleCount && (
        <button
          type="button"
          onClick={() => setVisibleCount((n) => n + PAGE_SIZE)}
          className="mt-3 w-full rounded-sm bg-hairline py-2 text-xs font-semibold text-secondary hover:bg-border"
        >
          Show {Math.min(PAGE_SIZE, rows.length - visibleCount)} more of {rows.length - visibleCount} remaining
        </button>
      )}

      {rows.length === 0 && <p className="py-8 text-center text-sm text-muted">No rows left to import.</p>}

      {stats.anyFlagged && (
        <p className="mt-3 text-xs text-overspend">Fields outlined in red couldn't be read confidently — please check them.</p>
      )}

      {error && (
        <p role="alert" className="mt-4 rounded-lg bg-overspend-soft px-3.5 py-2.5 text-sm text-overspend-ink">
          {error}
        </p>
      )}

      <div className="mt-6 flex flex-wrap items-center justify-end gap-3">
        {stats.needFixing > 0 && (
          <span className="mr-auto text-xs text-overspend">Fix the highlighted rows, or untick them, to continue.</span>
        )}
        <button type="button" onClick={onCancel} disabled={confirming} className="rounded-sm px-4 py-2.5 text-sm font-semibold text-secondary">
          Cancel
        </button>
        <button
          type="button"
          onClick={onConfirm}
          disabled={!canConfirm}
          className="rounded-sm bg-primary px-5 py-2.5 text-sm font-semibold text-white transition hover:brightness-110 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {confirming ? 'Saving…' : `Add ${stats.included} transaction${stats.included === 1 ? '' : 's'}`}
        </button>
      </div>
    </div>
  )
}
