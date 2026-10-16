import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api } from '../lib/api'
import { apiErrorMessage } from '../lib/apiError'
import { toBulkPayload, type ReviewRowDraft } from '../lib/reviewRows'
import type { ReviewRequest } from '../lib/reviewRequest'
import { CsvImportPanel } from '../components/CsvImportPanel'
import { ScreenshotScanner } from '../components/ScreenshotScanner'
import { TransactionReviewTable } from '../components/TransactionReviewTable'
import type { BulkCommitResponse, Category } from '../lib/types'

const HIGHLIGHT = 'rounded-xl ring-2 ring-primary/40 ring-offset-4 ring-offset-canvas'

export function ImportPage() {
  const [categories, setCategories] = useState<Category[]>([])
  const [categoriesError, setCategoriesError] = useState(false)
  const [review, setReview] = useState<ReviewRequest | null>(null)
  const [rows, setRows] = useState<ReviewRowDraft[]>([])
  const [confirming, setConfirming] = useState(false)
  const [reviewError, setReviewError] = useState<string | null>(null)
  const [result, setResult] = useState<BulkCommitResponse | null>(null)

  const [searchParams] = useSearchParams()
  const mode = searchParams.get('mode')
  const csvRef = useRef<HTMLDivElement>(null)
  const screenshotRef = useRef<HTMLDivElement>(null)

  const loadCategories = useCallback(() => {
    api
      .get<Category[]>('/categories')
      .then((res) => {
        setCategories(res.data)
        setCategoriesError(false)
      })
      .catch(() => setCategoriesError(true))
  }, [])

  useEffect(() => {
    loadCategories()
  }, [loadCategories])

  // Arriving from the dashboard's "Add transaction" menu: bring the chosen method into view.
  useEffect(() => {
    const target = mode === 'csv' ? csvRef.current : mode === 'screenshot' ? screenshotRef.current : null
    target?.scrollIntoView({ behavior: 'smooth', block: 'center' })
  }, [mode])

  const openReview = useCallback((request: ReviewRequest) => {
    setReview(request)
    setRows(request.rows)
    setReviewError(null)
    setResult(null)
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }, [])

  async function confirm() {
    if (!review) return
    const included = rows.filter((r) => r.include)
    setConfirming(true)
    setReviewError(null)
    try {
      const res = await api.post<BulkCommitResponse>('/transactions/bulk', {
        source: review.source,
        rows: included.map(toBulkPayload),
      })
      setResult(res.data)
      review.onCommitted(res.data)
      setReview(null)
    } catch (err) {
      // Stay on the review screen with everything the user edited intact.
      setReviewError(apiErrorMessage(err, "Couldn't save these transactions. Nothing was added — please try again."))
    } finally {
      setConfirming(false)
    }
  }

  function cancelReview() {
    review?.onCancel()
    setReview(null)
  }

  function headerAction() {
    review?.headerAction?.onClick()
    setReview(null)
  }

  return (
    <div>
      <div className="mb-8">
        <h1 className="font-heading text-h2 font-bold text-heading">Import transactions</h1>
        <p className="mt-1.5 text-sm text-muted">Upload a bank statement, or scan a payment screenshot</p>
      </div>

      {result && (
        <div role="status" className="mb-6 flex flex-wrap items-center justify-between gap-3 rounded-xl bg-positive-soft px-4 py-3 text-sm text-positive-ink">
          <span>
            <strong>
              {result.inserted} transaction{result.inserted === 1 ? '' : 's'} added
            </strong>
            {result.duplicates_skipped > 0 &&
              ` · ${result.duplicates_skipped} duplicate${result.duplicates_skipped === 1 ? '' : 's'} skipped`}
          </span>
          <span className="flex gap-4">
            <Link to="/transactions" className="font-semibold underline">
              View transactions
            </Link>
            <button onClick={() => setResult(null)} className="font-semibold">
              Dismiss
            </button>
          </span>
        </div>
      )}

      {categoriesError && (
        <p role="alert" className="mb-6 rounded-xl bg-warning-soft px-4 py-3 text-sm text-warning-ink">
          Couldn't load your categories, so the category picker may be empty.{' '}
          <button onClick={loadCategories} className="font-semibold underline">
            Retry
          </button>
        </p>
      )}

      {review && (
        <TransactionReviewTable
          title={review.title}
          subtitle={review.subtitle}
          notice={review.notice}
          rows={rows}
          onRowsChange={setRows}
          categories={categories}
          confirming={confirming}
          error={reviewError}
          onConfirm={confirm}
          onCancel={cancelReview}
          headerActions={
            <div className="flex items-center gap-3">
              {review.imageUrl && (
                <a href={review.imageUrl} target="_blank" rel="noreferrer" className="flex-none" title="Open the screenshot full size">
                  <img src={review.imageUrl} alt="The screenshot being reviewed" className="h-14 w-14 rounded-md border border-hairline object-cover" />
                </a>
              )}
              {review.headerAction && (
                <button onClick={headerAction} className="rounded-sm bg-hairline px-4 py-2 text-xs font-semibold text-secondary">
                  {review.headerAction.label}
                </button>
              )}
            </div>
          }
        />
      )}

      {/* The panels stay mounted (just hidden) while a review is open so an
          in-progress screenshot queue isn't lost. */}
      <div className={`grid grid-cols-1 items-start gap-6 lg:grid-cols-[1fr_360px] ${review ? 'hidden' : ''}`}>
        <div ref={csvRef} className={mode === 'csv' ? HIGHLIGHT : ''}>
          <CsvImportPanel onReview={openReview} onImported={loadCategories} />
        </div>

        <div ref={screenshotRef} className={mode === 'screenshot' ? HIGHLIGHT : ''}>
          <ScreenshotScanner onReview={openReview} onSaved={loadCategories} />
        </div>
      </div>
    </div>
  )
}
