import type { ReviewRowDraft } from './reviewRows'
import type { BulkCommitResponse } from './types'

/** What an import path (CSV, screenshot) hands to the shared review screen.
 * The review screen owns editing and saving; the source just supplies rows
 * and finds out how it ended. */
export interface ReviewRequest {
  source: 'csv' | 'screenshot'
  title: string
  subtitle?: string
  notice?: string
  rows: ReviewRowDraft[]
  /** Object URL of the source screenshot, shown beside the table so rows can be checked against it. */
  imageUrl?: string
  headerAction?: { label: string; onClick: () => void }
  onCommitted: (result: BulkCommitResponse) => void
  onCancel: () => void
}
