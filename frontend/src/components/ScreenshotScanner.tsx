import { useCallback, useEffect, useRef, useState } from 'react'
import type { AxiosError } from 'axios'
import { api } from '../lib/api'
import { apiErrorMessage } from '../lib/apiError'
import { rowsFromExtraction } from '../lib/reviewRows'
import type { ReviewRequest } from '../lib/reviewRequest'
import type { ExtractionBatch } from '../lib/types'

interface ScreenshotScannerProps {
  onReview: (request: ReviewRequest) => void
  onSaved: () => void
}

type ItemStatus = 'uploading' | 'extracted' | 'reviewing' | 'not_transaction' | 'error'

interface QueueItem {
  id: string
  file: File
  previewUrl: string
  status: ItemStatus
  batch?: ExtractionBatch
  error?: string
  // false when retrying can't help (the server needs setting up), so no Retry button is offered.
  retryable?: boolean
}

const ACCEPTED_TYPES = ['image/png', 'image/jpeg', 'image/webp', 'image/heic', 'image/heif']
const ACCEPTED_NAME = /\.(png|jpe?g|webp|heic|heif)$/i
const MAX_BYTES = 8 * 1024 * 1024

function newId() {
  return Math.random().toString(36).slice(2)
}

export function ScreenshotScanner({ onReview, onSaved }: ScreenshotScannerProps) {
  const [queue, setQueue] = useState<QueueItem[]>([])
  const [currentIndex, setCurrentIndex] = useState(0)
  const [dragOver, setDragOver] = useState(false)
  const [rejectedNotice, setRejectedNotice] = useState<string | null>(null)
  const inputRef = useRef<HTMLInputElement>(null)

  const updateItem = useCallback((id: string, patch: Partial<QueueItem>) => {
    setQueue((prev) => prev.map((it) => (it.id === id ? { ...it, ...patch } : it)))
  }, [])

  const processItem = useCallback(
    async (item: QueueItem) => {
      const form = new FormData()
      form.append('file', item.file)

      try {
        const res = await api.post<ExtractionBatch>('/transactions/extract-batch', form)
        if (res.data.transactions.length === 0) {
          updateItem(item.id, { status: 'not_transaction', batch: res.data })
        } else {
          updateItem(item.id, { status: 'extracted', batch: res.data })
        }
      } catch (err) {
        const status = (err as AxiosError).response?.status
        updateItem(item.id, { status: 'error', error: apiErrorMessage(err), retryable: status !== 503 })
      }
    },
    [updateItem],
  )

  const addFiles = useCallback(
    (files: File[]) => {
      const rejected: string[] = []
      const accepted: File[] = []
      for (const f of files) {
        if (!ACCEPTED_TYPES.includes(f.type) && !ACCEPTED_NAME.test(f.name)) rejected.push(`${f.name || 'a file'} (not an image)`)
        else if (f.size > MAX_BYTES) rejected.push(`${f.name || 'an image'} (over 8MB)`)
        else if (f.size === 0) rejected.push(`${f.name || 'a file'} (empty)`)
        else accepted.push(f)
      }
      setRejectedNotice(
        rejected.length > 0 ? `Skipped ${rejected.join(', ')}. Use PNG, JPG, WEBP or HEIC images up to 8MB.` : null,
      )
      if (accepted.length === 0) return

      const items: QueueItem[] = accepted.map((file) => ({
        id: newId(),
        file,
        previewUrl: URL.createObjectURL(file),
        status: 'uploading',
      }))
      setQueue((prev) => [...prev, ...items])
      items.forEach((item) => processItem(item))
    },
    [processItem],
  )

  const advance = useCallback(() => setCurrentIndex((i) => i + 1), [])

  const current = queue[currentIndex]

  // As soon as the current screenshot has been read, hand its rows to the
  // shared review screen. Marking it 'reviewing' first stops this re-firing.
  useEffect(() => {
    if (!current || current.status !== 'extracted' || !current.batch) return
    const item = current
    updateItem(item.id, { status: 'reviewing' })

    const count = item.batch!.transactions.length
    onReview({
      source: 'screenshot',
      title: count === 1 ? 'Review this transaction' : `Review ${count} transactions`,
      subtitle: `${item.file.name || 'Screenshot'} · read by AI — check each row against the image before saving`,
      notice: item.batch!.notes ?? undefined,
      rows: rowsFromExtraction(item.batch!),
      imageUrl: item.previewUrl,
      onCommitted: () => {
        URL.revokeObjectURL(item.previewUrl)
        onSaved()
        advance()
      },
      onCancel: () => {
        URL.revokeObjectURL(item.previewUrl)
        advance()
      },
    })
  }, [current, updateItem, onReview, onSaved, advance])

  // Ctrl/Cmd+V of a screenshot — the primary way most people will actually use this.
  useEffect(() => {
    function onPaste(e: ClipboardEvent) {
      const files = Array.from(e.clipboardData?.items ?? [])
        .filter((it) => it.kind === 'file' && it.type.startsWith('image/'))
        .map((it) => it.getAsFile())
        .filter((f): f is File => f !== null)
      if (files.length > 0) addFiles(files)
    }
    document.addEventListener('paste', onPaste)
    return () => document.removeEventListener('paste', onPaste)
  }, [addFiles])

  const queueRef = useRef(queue)
  queueRef.current = queue
  useEffect(() => {
    return () => {
      queueRef.current.forEach((it) => URL.revokeObjectURL(it.previewUrl))
    }
  }, [])

  const remaining = queue.length - currentIndex

  function retry(item: QueueItem) {
    updateItem(item.id, { status: 'uploading', error: undefined, retryable: undefined })
    processItem(item)
  }

  return (
    <div>
      {queue.length > 0 && remaining > 0 && (
        <div className="mb-3 flex items-center justify-between">
          <span className="text-xs font-semibold tracking-wide text-muted uppercase">
            Screenshot {currentIndex + 1} of {queue.length}
          </span>
          <button onClick={() => inputRef.current?.click()} className="text-xs font-semibold text-primary">
            + Add more
          </button>
        </div>
      )}

      {rejectedNotice && (
        <p role="alert" className="mb-3 rounded-lg bg-warning-soft px-3 py-2 text-xs text-warning-ink">
          {rejectedNotice}
        </p>
      )}

      {current && current.status !== 'reviewing' ? (
        <QueueItemCard item={current} onRetry={() => retry(current)} onSkip={advance} />
      ) : !current ? (
        <div
          onDragOver={(e) => {
            e.preventDefault()
            setDragOver(true)
          }}
          onDragLeave={() => setDragOver(false)}
          onDrop={(e) => {
            e.preventDefault()
            setDragOver(false)
            addFiles(Array.from(e.dataTransfer.files))
          }}
          className={`rounded-xl border-[1.5px] border-dashed p-8 text-center transition-colors ${
            dragOver ? 'border-cyan bg-cyan-soft/30' : 'border-border bg-canvas'
          }`}
        >
          <div className="mx-auto mb-3 flex h-10 w-10 items-center justify-center rounded-md bg-cyan-soft">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <rect x="3" y="5" width="18" height="14" rx="2" stroke="var(--color-cyan-ink)" strokeWidth="1.6" />
              <circle cx="9" cy="11" r="2" stroke="var(--color-cyan-ink)" strokeWidth="1.6" />
              <path d="M4 17 L9 13 L12 15.5 L16 12 L20 16" stroke="var(--color-cyan-ink)" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </div>
          <div className="font-heading text-sm font-semibold text-heading">Scan a screenshot</div>
          <div className="mt-1.5 text-xs text-muted">
            A payment confirmation, bank SMS, receipt, or a whole statement page — drop it, paste it (Ctrl+V), or pick a file
          </div>
          <button
            onClick={() => inputRef.current?.click()}
            className="mt-4 rounded-sm border border-primary-border bg-card px-4 py-2 text-xs font-semibold text-primary"
          >
            Choose image
          </button>
          <div className="mt-2 text-[11px] text-muted">PNG, JPG, WEBP, HEIC · up to 8MB · not stored</div>
        </div>
      ) : null}

      <input
        ref={inputRef}
        type="file"
        accept="image/png,image/jpeg,image/webp,image/heic,image/heif"
        multiple
        className="hidden"
        onChange={(e) => {
          if (e.target.files) addFiles(Array.from(e.target.files))
          e.target.value = ''
        }}
      />
    </div>
  )
}

function QueueItemCard({ item, onRetry, onSkip }: { item: QueueItem; onRetry: () => void; onSkip: () => void }) {
  if (item.status === 'uploading' || item.status === 'extracted') {
    return (
      <div role="status" aria-live="polite" className="card-lifted flex items-center gap-4 p-5">
        <img src={item.previewUrl} alt="" className="h-16 w-16 rounded-md object-cover" />
        <div className="flex-1">
          <div className="text-sm font-semibold text-heading">Reading screenshot…</div>
          <div className="mt-0.5 text-xs text-muted">This can take 10–20 seconds for a long statement.</div>
          <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-hairline">
            <div className="h-full w-1/2 animate-pulse rounded-full bg-primary" />
          </div>
        </div>
      </div>
    )
  }

  if (item.status === 'not_transaction') {
    return (
      <div className="card-lifted p-6 text-center">
        <img src={item.previewUrl} alt="" className="mx-auto mb-4 h-20 w-20 rounded-md object-cover opacity-60" />
        <div className="font-heading text-sm font-semibold text-heading">Nothing financial found</div>
        <p className="mx-auto mt-1.5 max-w-xs text-xs text-muted">
          {item.batch?.notes ?? "This doesn't look like a payment confirmation, receipt, statement, or bank message."}
        </p>
        <div className="mt-4 flex justify-center gap-2">
          <button onClick={onSkip} className="rounded-sm bg-hairline px-4 py-2 text-xs font-semibold text-secondary">
            Skip
          </button>
          <button onClick={onRetry} className="rounded-sm bg-primary px-4 py-2 text-xs font-semibold text-white">
            Try again
          </button>
        </div>
      </div>
    )
  }

  return (
    <div role="alert" className="rounded-xl border border-overspend/30 bg-overspend-soft p-6 text-center">
      <div className="font-heading text-sm font-semibold text-overspend-ink">
        {item.retryable === false ? "Screenshot reading isn't available" : "Couldn't read this image"}
      </div>
      <p className="mx-auto mt-1.5 max-w-xs text-xs text-secondary">{item.error}</p>
      <div className="mt-4 flex justify-center gap-2">
        <button onClick={onSkip} className="rounded-sm bg-hairline px-4 py-2 text-xs font-semibold text-secondary">
          Skip
        </button>
        {item.retryable !== false && (
          <button onClick={onRetry} className="rounded-sm bg-primary px-4 py-2 text-xs font-semibold text-white">
            Retry
          </button>
        )}
      </div>
    </div>
  )
}
