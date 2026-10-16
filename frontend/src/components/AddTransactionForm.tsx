import { useId, useRef, useState } from 'react'
import { api } from '../lib/api'
import { apiErrorMessage } from '../lib/apiError'
import { formatMinor } from '../lib/money'
import {
  FIELD_ORDER,
  MAX_DESCRIPTION_LENGTH,
  duplicateFromApi,
  fieldErrorsFromApi,
  hasNoResponse,
  isTimeout,
  latestAllowedDateISO,
  todayISO,
  validateTxnForm,
  type DuplicateConflict,
  type FieldErrors,
  type TxnField,
  type TxnFormValues,
  type TxnType,
} from '../lib/txnForm'
import type { Category, Transaction } from '../lib/types'

const REQUEST_TIMEOUT_MS = 15_000

interface AddTransactionFormProps {
  categories: Category[]
  /** Called after a successful save (and when the user says a flagged duplicate is the one just added) so the page can refresh its list. */
  onAdded: () => void
  onClose: () => void
  /** The list below is filtered, so the new row may not be visible. */
  filtersActive?: boolean
}

type Status = 'idle' | 'saving' | 'success'

const emptyValues = (type: TxnType = 'expense', date: string = todayISO()): TxnFormValues => ({
  type,
  amount: '',
  date,
  description: '',
  category_id: '',
})

// index.css has an unlayered `* { border-color }` that beats Tailwind's border
// colour utilities, so the invalid outline has to be an inline style.
const invalidStyle = (invalid: boolean) => (invalid ? { borderColor: 'var(--color-overspend)' } : undefined)
const inputClass =
  'w-full min-w-0 rounded-lg border border-border bg-card px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-primary/30 disabled:opacity-60'

export function AddTransactionForm({ categories, onAdded, onClose, filtersActive = false }: AddTransactionFormProps) {
  const uid = useId()
  const [values, setValues] = useState<TxnFormValues>(() => emptyValues())
  const [errors, setErrors] = useState<FieldErrors>({})
  const [status, setStatus] = useState<Status>('idle')
  const [formError, setFormError] = useState<string | null>(null)
  const [duplicate, setDuplicate] = useState<DuplicateConflict | null>(null)
  const [saved, setSaved] = useState<string | null>(null)

  // A ref, not state: a second click can land before React re-renders the
  // disabled button, so re-entrancy has to be blocked synchronously.
  const inFlight = useRef(false)
  const fieldRefs = useRef<Partial<Record<TxnField, HTMLElement | null>>>({})

  const id = (field: string) => `${uid}-${field}`
  const errorId = (field: TxnField) => `${uid}-${field}-error`
  const saving = status === 'saving'

  function focusFirstInvalid(fieldErrors: FieldErrors) {
    const first = FIELD_ORDER.find((f) => fieldErrors[f])
    if (first) fieldRefs.current[first]?.focus()
  }

  function update<K extends keyof TxnFormValues>(key: K, value: TxnFormValues[K]) {
    setValues((v) => ({ ...v, [key]: value }))
    // Clear a field's error as soon as the user starts fixing it.
    if (key in errors) setErrors((e) => ({ ...e, [key]: undefined }))
    setFormError(null)
    setDuplicate(null)
  }

  async function submit(allowDuplicate = false) {
    if (inFlight.current) return

    const { errors: found, payload } = validateTxnForm(values)
    if (!payload) {
      setErrors(found)
      setFormError(null)
      focusFirstInvalid(found)
      return
    }

    inFlight.current = true
    setStatus('saving')
    setErrors({})
    setFormError(null)
    setDuplicate(null)

    try {
      const res = await api.post<Transaction>(
        '/transactions',
        { ...payload, allow_duplicate: allowDuplicate },
        { timeout: REQUEST_TIMEOUT_MS },
      )
      setSaved(`${formatMinor(payload.amount_minor)} · ${res.data.description}`)
      setStatus('success')
      onAdded()
    } catch (err) {
      setStatus('idle')

      const conflict = duplicateFromApi(err)
      if (conflict) {
        setDuplicate(conflict)
        return
      }

      const { fields, general } = fieldErrorsFromApi(err)
      if (Object.keys(fields).length > 0) {
        setErrors(fields)
        if (general) setFormError(general)
        focusFirstInvalid(fields)
        return
      }

      if (isTimeout(err)) {
        setFormError(
          "This is taking too long. It may or may not have saved — you can safely try again, and we'll warn you if it did.",
        )
      } else if (hasNoResponse(err)) {
        setFormError("Can't reach the server. Check your connection and try again.")
      } else {
        setFormError(general ?? apiErrorMessage(err, "Couldn't save the transaction. Please try again."))
      }
    } finally {
      inFlight.current = false
    }
  }

  function addAnother() {
    setValues((v) => emptyValues(v.type, v.date))
    setErrors({})
    setFormError(null)
    setDuplicate(null)
    setSaved(null)
    setStatus('idle')
  }

  if (status === 'success' && saved) {
    return (
      <div role="status" className="card flex flex-wrap items-center justify-between gap-3 p-4">
        <div className="text-sm">
          <span className="font-semibold text-positive-ink">✓ Added</span> <span className="text-heading">{saved}</span>
          {filtersActive && <span className="ml-2 text-xs text-muted">Filters are on, so it may not show in the list below.</span>}
        </div>
        <div className="flex gap-2">
          <button type="button" onClick={onClose} className="rounded-lg px-3 py-1.5 text-sm font-semibold text-secondary hover:bg-hairline">
            Done
          </button>
          <button type="button" onClick={addAnother} className="rounded-lg bg-primary px-3 py-1.5 text-sm font-semibold text-white">
            Add another
          </button>
        </div>
      </div>
    )
  }

  const fieldError = (field: TxnField) =>
    errors[field] ? (
      <p id={errorId(field)} className="mt-1 text-xs text-overspend-ink">
        {errors[field]}
      </p>
    ) : null

  const aria = (field: TxnField) => ({
    'aria-invalid': errors[field] ? true : undefined,
    'aria-describedby': errors[field] ? errorId(field) : undefined,
  })

  const label = values.type === 'expense' ? 'Add expense' : 'Add income'

  return (
    <form
      noValidate
      onSubmit={(e) => {
        e.preventDefault()
        void submit(false)
      }}
      aria-label="Add a transaction"
      className="card space-y-4 p-4"
    >
      <fieldset className="flex flex-wrap items-center gap-x-5 gap-y-2" disabled={saving}>
        <legend className="sr-only">Type</legend>
        {(['expense', 'income'] as const).map((type) => (
          <label key={type} className="flex cursor-pointer items-center gap-2 text-sm font-medium text-heading">
            <input
              type="radio"
              name={`${uid}-type`}
              value={type}
              checked={values.type === type}
              onChange={() => update('type', type)}
              className="accent-primary"
            />
            {type === 'expense' ? 'Expense (money out)' : 'Income (money in)'}
          </label>
        ))}
      </fieldset>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div>
          <label htmlFor={id('amount')} className="mb-1 block text-xs font-medium text-muted">
            Amount (₹)
          </label>
          <input
            id={id('amount')}
            ref={(el) => {
              fieldRefs.current.amount = el
            }}
            type="text"
            inputMode="decimal"
            autoComplete="off"
            placeholder="e.g. 1,200.50"
            value={values.amount}
            disabled={saving}
            onChange={(e) => update('amount', e.target.value)}
            className={`${inputClass} tabular-nums`}
            style={invalidStyle(Boolean(errors.amount))}
            {...aria('amount')}
          />
          {fieldError('amount')}
        </div>

        <div>
          <label htmlFor={id('date')} className="mb-1 block text-xs font-medium text-muted">
            Date
          </label>
          <input
            id={id('date')}
            ref={(el) => {
              fieldRefs.current.date = el
            }}
            type="date"
            max={latestAllowedDateISO()}
            value={values.date}
            disabled={saving}
            onChange={(e) => update('date', e.target.value)}
            className={inputClass}
            style={invalidStyle(Boolean(errors.date))}
            {...aria('date')}
          />
          {fieldError('date')}
        </div>

        <div className="sm:col-span-2 lg:col-span-2">
          <label htmlFor={id('description')} className="mb-1 block text-xs font-medium text-muted">
            Description
          </label>
          <input
            id={id('description')}
            ref={(el) => {
              fieldRefs.current.description = el
            }}
            type="text"
            maxLength={MAX_DESCRIPTION_LENGTH}
            autoComplete="off"
            placeholder="e.g. Swiggy dinner"
            value={values.description}
            disabled={saving}
            onChange={(e) => update('description', e.target.value)}
            className={inputClass}
            style={invalidStyle(Boolean(errors.description))}
            {...aria('description')}
          />
          {fieldError('description')}
        </div>

        <div className="sm:col-span-2">
          <label htmlFor={id('category')} className="mb-1 block text-xs font-medium text-muted">
            Category
          </label>
          <select
            id={id('category')}
            ref={(el) => {
              fieldRefs.current.category_id = el
            }}
            value={values.category_id}
            disabled={saving}
            onChange={(e) => update('category_id', e.target.value)}
            className={inputClass}
            style={invalidStyle(Boolean(errors.category_id))}
            {...aria('category_id')}
          >
            <option value="">Auto-categorize</option>
            {categories.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
          {fieldError('category_id')}
        </div>
      </div>

      {duplicate && (
        <div role="alert" className="rounded-lg bg-warning-soft px-3.5 py-3 text-sm text-warning-ink">
          <p className="font-semibold">Looks like this was just added</p>
          <p className="mt-0.5">{duplicate.message}</p>
          <div className="mt-3 flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => void submit(true)}
              disabled={saving}
              className="rounded-lg bg-primary px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-60"
            >
              {saving ? 'Adding…' : 'Add it anyway'}
            </button>
            <button
              type="button"
              onClick={() => {
                onAdded()
                onClose()
              }}
              className="rounded-lg bg-card px-3 py-1.5 text-xs font-semibold text-secondary"
            >
              No, that's the one I just added
            </button>
          </div>
        </div>
      )}

      {formError && (
        <p role="alert" className="rounded-lg bg-overspend-soft px-3.5 py-2.5 text-sm text-overspend-ink">
          {formError}
        </p>
      )}

      <div className="flex flex-wrap items-center justify-end gap-3">
        <button type="button" onClick={onClose} disabled={saving} className="rounded-lg px-3 py-2 text-sm font-semibold text-secondary hover:bg-hairline disabled:opacity-60">
          Cancel
        </button>
        <button
          type="submit"
          disabled={saving}
          className="rounded-lg bg-primary px-5 py-2 text-sm font-semibold text-white transition hover:brightness-110 disabled:cursor-not-allowed disabled:opacity-60"
        >
          {saving ? 'Adding…' : formError ? 'Try again' : label}
        </button>
      </div>
    </form>
  )
}
