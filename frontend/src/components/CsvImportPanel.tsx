import { useRef, useState } from 'react'
import { api } from '../lib/api'
import { apiErrorMessage } from '../lib/apiError'
import { rowsFromCsvReview } from '../lib/reviewRows'
import type { ReviewRequest } from '../lib/reviewRequest'
import type { ColumnMapping, UploadPreviewResponse, UploadReviewResponse } from '../lib/types'

interface CsvImportPanelProps {
  onReview: (request: ReviewRequest) => void
  onImported: () => void
}

type Phase = 'empty' | 'uploading' | 'mapping' | 'reviewing' | 'with-review' | 'error'

const MAX_CSV_BYTES = 5 * 1024 * 1024
const ALLOWED_EXTENSIONS = /\.(csv|tsv|txt)$/i

const FIELD_LABELS: Record<keyof ColumnMapping, string> = {
  date: 'Date',
  description: 'Description',
  amount: 'Amount',
  debit: 'Debit (money out)',
  credit: 'Credit (money in)',
}

function isComplete(m: ColumnMapping): boolean {
  return Boolean(m.date && m.description && (m.amount || m.debit || m.credit))
}

export function CsvImportPanel({ onReview, onImported }: CsvImportPanelProps) {
  const [phase, setPhase] = useState<Phase>('empty')
  const [fileName, setFileName] = useState('')
  const [preview, setPreview] = useState<UploadPreviewResponse | null>(null)
  const [mapping, setMapping] = useState<ColumnMapping | null>(null)
  const [splitAmount, setSplitAmount] = useState(false)
  const [uploadPct, setUploadPct] = useState(0)
  const [error, setError] = useState<string | null>(null)
  const [dragOver, setDragOver] = useState(false)
  const inputRef = useRef<HTMLInputElement>(null)

  function reset() {
    setPhase('empty')
    setPreview(null)
    setMapping(null)
    setSplitAmount(false)
    setUploadPct(0)
    setError(null)
    if (inputRef.current) inputRef.current.value = ''
  }

  async function handleFile(file: File) {
    setError(null)
    if (!ALLOWED_EXTENSIONS.test(file.name)) {
      setError(
        /\.(xlsx?|pdf)$/i.test(file.name)
          ? "That isn't a CSV. Export or save your statement as CSV and upload that."
          : 'Please choose a .csv file.',
      )
      setPhase('error')
      return
    }
    if (file.size === 0) {
      setError('That file is empty.')
      setPhase('error')
      return
    }
    if (file.size > MAX_CSV_BYTES) {
      setError(`That file is ${(file.size / 1024 / 1024).toFixed(1)}MB — the limit is ${MAX_CSV_BYTES / 1024 / 1024}MB.`)
      setPhase('error')
      return
    }

    setFileName(file.name)
    setUploadPct(0)
    setPhase('uploading')

    const form = new FormData()
    form.append('file', file)

    try {
      const res = await api.post<UploadPreviewResponse>('/transactions/upload/preview', form, {
        onUploadProgress: (e) => setUploadPct(e.total ? Math.round((e.loaded / e.total) * 100) : 0),
      })
      setPreview(res.data)
      setMapping(res.data.suggested_mapping)
      setSplitAmount(!res.data.suggested_mapping.amount && Boolean(res.data.suggested_mapping.debit || res.data.suggested_mapping.credit))

      if (isComplete(res.data.suggested_mapping)) {
        await runReview(res.data, res.data.suggested_mapping, file.name)
      } else {
        setPhase('mapping')
      }
    } catch (err) {
      setError(apiErrorMessage(err))
      setPhase('error')
    }
  }

  async function runReview(current: UploadPreviewResponse, chosen: ColumnMapping, name: string) {
    setPhase('reviewing')
    setError(null)
    try {
      const res = await api.post<UploadReviewResponse>('/transactions/upload/review', {
        upload_token: current.upload_token,
        mapping: chosen,
      })
      const skipped = res.data.unparseable_skipped
      setPhase('with-review')
      onReview({
        source: 'csv',
        title: 'Review your statement',
        subtitle: `${name} · ${res.data.rows.length} transaction${res.data.rows.length === 1 ? '' : 's'} read`,
        notice:
          skipped > 0
            ? `${skipped} row${skipped === 1 ? '' : 's'} couldn't be read (bad date or amount) and ${skipped === 1 ? 'was' : 'were'} left out. If that looks wrong, check the column mapping.`
            : undefined,
        rows: rowsFromCsvReview(res.data.rows),
        headerAction: { label: 'Change columns', onClick: () => setPhase('mapping') },
        onCommitted: () => {
          onImported()
          reset()
        },
        onCancel: reset,
      })
    } catch (err) {
      // Stay on the mapping step so a wrong mapping can be fixed in place.
      setError(apiErrorMessage(err))
      setPhase('mapping')
    }
  }

  function setField(field: keyof ColumnMapping, value: string) {
    setMapping((m) => (m ? { ...m, [field]: value || null } : m))
  }

  function chooseAmountMode(split: boolean) {
    setSplitAmount(split)
    setMapping((m) => (m ? (split ? { ...m, amount: null } : { ...m, debit: null, credit: null }) : m))
  }

  if (phase === 'with-review') {
    return null
  }

  if (phase === 'empty' || phase === 'uploading' || phase === 'reviewing') {
    const busy = phase !== 'empty'
    return (
      <div
        onDragOver={(e) => {
          e.preventDefault()
          if (!busy) setDragOver(true)
        }}
        onDragLeave={() => setDragOver(false)}
        onDrop={(e) => {
          e.preventDefault()
          setDragOver(false)
          const file = e.dataTransfer.files[0]
          if (file && !busy) handleFile(file)
        }}
        className={`rounded-xl border-[1.5px] border-dashed bg-card p-10 text-center transition-colors sm:p-16 ${
          dragOver ? 'border-cyan bg-cyan-soft/30' : 'border-cyan'
        }`}
      >
        <div className="mx-auto mb-5 flex h-14 w-14 items-center justify-center rounded-md bg-cyan-soft">
          <svg width="26" height="26" viewBox="0 0 24 24" fill="none" aria-hidden="true">
            <path d="M12 4 V16 M7 9 L12 4 L17 9 M5 20 H19" stroke="var(--color-cyan-ink)" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </div>
        {busy ? (
          <div role="status" aria-live="polite">
            <div className="font-heading text-h4 font-semibold text-heading">
              {phase === 'uploading' ? `Uploading ${fileName}…` : `Reading ${fileName}…`}
            </div>
            <div className="mt-2 text-sm text-muted">
              {phase === 'uploading' ? `${uploadPct}%` : 'Detecting columns, dates and categories'}
            </div>
            <div className="mx-auto mt-4 h-1.5 w-full max-w-xs overflow-hidden rounded-full bg-hairline">
              {phase === 'uploading' ? (
                <div className="h-full rounded-full bg-primary transition-all" style={{ width: `${uploadPct}%` }} />
              ) : (
                <div className="h-full w-1/2 animate-pulse rounded-full bg-primary" />
              )}
            </div>
          </div>
        ) : (
          <>
            <div className="font-heading text-h4 font-semibold text-heading">Drop your statement here</div>
            <div className="mt-2 mb-6 text-sm text-muted">CSV from any bank — we'll handle the rest. Up to 5MB.</div>
            <button
              onClick={() => inputRef.current?.click()}
              className="rounded-sm bg-primary px-5 py-2.5 text-sm font-semibold text-white transition hover:brightness-110"
            >
              Browse files
            </button>
          </>
        )}
        <input
          ref={inputRef}
          type="file"
          accept=".csv,.tsv,.txt,text/csv,text/plain"
          className="hidden"
          onChange={(e) => {
            const file = e.target.files?.[0]
            if (file) handleFile(file)
          }}
        />
      </div>
    )
  }

  if (phase === 'error') {
    return (
      <div role="alert" className="rounded-xl border border-overspend/30 bg-overspend-soft p-8 text-center">
        <div className="font-heading text-h4 font-semibold text-overspend-ink">Couldn't import that file</div>
        <p className="mt-2 text-sm text-secondary">{error}</p>
        <button onClick={reset} className="mt-5 rounded-sm bg-primary px-5 py-2.5 text-sm font-semibold text-white">
          Try again
        </button>
      </div>
    )
  }

  // phase === 'mapping'
  if (!preview || !mapping) return null
  const options = preview.columns
  const fieldRows: (keyof ColumnMapping)[] = splitAmount ? ['date', 'description', 'debit', 'credit'] : ['date', 'description', 'amount']

  return (
    <div className="card-lifted p-5 sm:p-8">
      <div className="mb-1 font-heading text-h4 font-semibold text-heading">Check the columns</div>
      <p className="mb-5 text-sm text-secondary">
        {isComplete(preview.suggested_mapping)
          ? 'Change any column that was picked wrong, then continue.'
          : "We couldn't recognise every column in "}
        {!isComplete(preview.suggested_mapping) && <strong className="text-heading">{fileName}</strong>}
        {!isComplete(preview.suggested_mapping) && ' — pick which column is which.'}
      </p>

      {error && (
        <p role="alert" className="mb-4 rounded-lg bg-overspend-soft px-3.5 py-2.5 text-sm text-overspend-ink">
          {error}
        </p>
      )}

      <fieldset className="mb-4 flex flex-wrap gap-4 text-sm">
        <legend className="sr-only">How are amounts laid out?</legend>
        <label className="flex items-center gap-2">
          <input type="radio" name="amount-mode" checked={!splitAmount} onChange={() => chooseAmountMode(false)} className="accent-primary" />
          One amount column (negative = money out)
        </label>
        <label className="flex items-center gap-2">
          <input type="radio" name="amount-mode" checked={splitAmount} onChange={() => chooseAmountMode(true)} className="accent-primary" />
          Separate debit and credit columns
        </label>
      </fieldset>

      <div className="mb-6 grid grid-cols-1 gap-4 sm:grid-cols-2">
        {fieldRows.map((field) => (
          <label key={field} className="block">
            <span className="mb-1.5 block text-xs text-muted">{FIELD_LABELS[field]}</span>
            <select
              value={mapping[field] ?? ''}
              onChange={(e) => setField(field, e.target.value)}
              className="w-full rounded-md border border-border bg-canvas px-3 py-2 text-sm"
            >
              <option value="">— not in this file —</option>
              {options.map((col) => (
                <option key={col} value={col}>
                  {col}
                </option>
              ))}
            </select>
          </label>
        ))}
      </div>

      <div className="mb-6 overflow-x-auto rounded-lg border border-hairline">
        <table className="w-full text-left text-xs">
          <thead className="bg-canvas text-muted">
            <tr>
              {options.map((col) => (
                <th key={col} className="whitespace-nowrap px-3 py-2 font-semibold">
                  {col}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {preview.sample_rows.slice(0, 3).map((row, i) => (
              <tr key={i} className="border-t border-hairline">
                {options.map((col) => (
                  <td key={col} className="max-w-[180px] truncate whitespace-nowrap px-3 py-2 text-body">
                    {row[col]}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="flex flex-wrap items-center justify-end gap-3">
        {!isComplete(mapping) && <span className="mr-auto text-xs text-muted">Pick a date, a description, and an amount to continue.</span>}
        <button onClick={reset} className="rounded-sm px-4 py-2.5 text-sm font-semibold text-secondary">
          Cancel
        </button>
        <button
          onClick={() => runReview(preview, mapping, fileName)}
          disabled={!isComplete(mapping)}
          className="rounded-sm bg-primary px-5 py-2.5 text-sm font-semibold text-white transition hover:brightness-110 disabled:cursor-not-allowed disabled:opacity-50"
        >
          Continue
        </button>
      </div>
    </div>
  )
}
