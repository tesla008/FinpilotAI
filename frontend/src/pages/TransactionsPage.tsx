import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api } from '../lib/api'
import { apiErrorMessage } from '../lib/apiError'
import { useCurrency } from '../lib/currency'
import { formatDate, formatMoney } from '../lib/format'
import { AddTransactionForm } from '../components/AddTransactionForm'
import { Skeleton } from '../components/Skeleton'
import type { Category, Transaction } from '../lib/types'

export function TransactionsPage() {
  const currency = useCurrency()
  const [searchParams] = useSearchParams()
  const [transactions, setTransactions] = useState<Transaction[] | null>(null)
  const [categories, setCategories] = useState<Category[]>([])
  // Seeded from the URL so links from the dashboard (e.g. "see these
  // transactions") land already filtered — category_id/date_from/date_to
  // match GET /transactions' own query params, so no translation needed.
  const [search, setSearch] = useState(() => searchParams.get('search') ?? '')
  const [categoryFilter, setCategoryFilter] = useState(() => searchParams.get('category_id') ?? '')
  const [dateFrom, setDateFrom] = useState(() => searchParams.get('date_from') ?? '')
  const [dateTo, setDateTo] = useState(() => searchParams.get('date_to') ?? '')
  const [showAddForm, setShowAddForm] = useState(() => searchParams.get('openAdd') === '1')

  const [loadError, setLoadError] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  // Only the newest list request may update the screen: without this, a slow
  // earlier response (e.g. a search keystroke) can land after the refresh that
  // follows a successful add and overwrite it with stale rows.
  const loadSeq = useRef(0)

  async function loadTransactions() {
    const params: Record<string, string> = {}
    if (search) params.search = search
    if (categoryFilter) params.category_id = categoryFilter
    if (dateFrom) params.date_from = dateFrom
    if (dateTo) params.date_to = dateTo
    const seq = ++loadSeq.current
    try {
      const res = await api.get<Transaction[]>('/transactions', { params })
      if (seq !== loadSeq.current) return
      setTransactions(res.data)
      setLoadError(null)
    } catch (err) {
      if (seq !== loadSeq.current) return
      setLoadError(apiErrorMessage(err, "Couldn't load your transactions."))
    }
  }

  useEffect(() => {
    api
      .get<Category[]>('/categories')
      .then((res) => setCategories(res.data))
      .catch((err) => setActionError(apiErrorMessage(err, "Couldn't load your categories.")))
  }, [])

  useEffect(() => {
    setTransactions(null)
    setLoadError(null)
    const t = setTimeout(loadTransactions, 250) // debounce search/filter changes
    return () => clearTimeout(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [search, categoryFilter, dateFrom, dateTo])

  async function handleCategoryChange(txnId: string, categoryId: string) {
    setActionError(null)
    try {
      await api.patch(`/transactions/${txnId}`, { category_id: categoryId || null }) // '' = the Uncategorized option
    } catch (err) {
      setActionError(apiErrorMessage(err, "Couldn't change the category."))
    }
    loadTransactions() // refresh either way so the list shows what's actually saved
  }

  async function handleDelete(txnId: string) {
    setActionError(null)
    try {
      await api.delete(`/transactions/${txnId}`)
    } catch (err) {
      setActionError(apiErrorMessage(err, "Couldn't delete the transaction."))
    }
    loadTransactions()
  }

  function exportCsv() {
    window.open(`${api.defaults.baseURL}/reports/transactions/export.csv`, '_blank')
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <h1 className="font-heading text-xl font-semibold text-heading">Transactions</h1>
        <div className="flex flex-wrap gap-2">
          <button onClick={exportCsv} className="rounded-lg border border-border bg-white px-3 py-1.5 text-sm font-medium text-secondary hover:bg-black/[0.02]">
            Export CSV
          </button>
          <button onClick={() => setShowAddForm((v) => !v)} className="rounded-lg border border-border bg-white px-3 py-1.5 text-sm font-medium text-secondary hover:bg-black/[0.02]">
            Add manually
          </button>
          <Link to="/import?mode=csv" className="rounded-lg bg-primary px-3 py-1.5 text-sm font-semibold text-white">
            Import CSV
          </Link>
        </div>
      </div>

      {showAddForm && (
        <AddTransactionForm
          categories={categories}
          onAdded={loadTransactions}
          onClose={() => setShowAddForm(false)}
          filtersActive={Boolean(search || categoryFilter || dateFrom || dateTo)}
        />
      )}

      {actionError && (
        <p role="alert" className="flex items-start justify-between gap-3 rounded-xl bg-overspend-soft px-4 py-3 text-sm text-overspend-ink">
          <span>{actionError}</span>
          <button type="button" onClick={() => setActionError(null)} className="flex-none font-semibold">
            Dismiss
          </button>
        </p>
      )}

      {loadError && (
        <div role="alert" className="card-lifted flex flex-wrap items-center justify-between gap-3 px-5 py-4 text-sm">
          <span className="text-overspend-ink">{loadError}</span>
          <button
            type="button"
            onClick={() => {
              setLoadError(null)
              void loadTransactions()
            }}
            className="rounded-lg bg-primary px-3 py-1.5 text-sm font-semibold text-white"
          >
            Try again
          </button>
        </div>
      )}

      <div className="card flex flex-wrap gap-3 p-4">
        <input placeholder="Search description…" value={search} onChange={(e) => setSearch(e.target.value)} className="flex-1 min-w-[180px] rounded-lg border border-border px-3 py-1.5 text-sm" />
        <select value={categoryFilter} onChange={(e) => setCategoryFilter(e.target.value)} className="rounded-lg border border-border px-3 py-1.5 text-sm">
          <option value="">All categories</option>
          {categories.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </select>
        <input type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} className="rounded-lg border border-border px-3 py-1.5 text-sm" />
        <input type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} className="rounded-lg border border-border px-3 py-1.5 text-sm" />
      </div>

      {/* Table on md+; below that the same rows render as a stacked card
          list instead — a table forced into a narrow viewport just gets
          horizontal scroll, which loses "amount" and "delete" off-screen. */}
      <div className="card-lifted hidden overflow-hidden md:block">
        <table className="w-full text-sm">
          <thead className="border-b border-border bg-canvas text-xs uppercase text-muted">
            <tr>
              <th className="px-4 py-3 text-left font-medium">Date</th>
              <th className="px-4 py-3 text-left font-medium">Description</th>
              <th className="px-4 py-3 text-left font-medium">Category</th>
              <th className="px-4 py-3 text-right font-medium">Amount</th>
              <th className="px-4 py-3"></th>
            </tr>
          </thead>
          <tbody>
            {transactions === null && !loadError &&
              [1, 2, 3, 4, 5].map((i) => (
                <tr key={i} className="border-t border-border">
                  <td className="px-4 py-3" colSpan={5}>
                    <Skeleton className="h-5 w-full" />
                  </td>
                </tr>
              ))}
            {transactions?.length === 0 && (
              <tr>
                <td colSpan={5} className="px-4 py-8 text-center text-sm text-muted">
                  No transactions match these filters.
                </td>
              </tr>
            )}
            {transactions?.map((t) => (
              <tr key={t.id} className="border-t border-border hover:bg-black/[0.015]">
                <td className="px-4 py-2.5 text-secondary">{formatDate(t.date)}</td>
                <td className="px-4 py-2.5 text-heading">{t.description}</td>
                <td className="px-4 py-2.5">
                  <select
                    value={t.category_id ?? ''}
                    onChange={(e) => handleCategoryChange(t.id, e.target.value)}
                    className="rounded-md border border-transparent bg-transparent text-xs text-secondary hover:border-border"
                  >
                    <option value="">Uncategorized</option>
                    {categories.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name}
                      </option>
                    ))}
                  </select>
                </td>
                <td className={`money px-4 py-2.5 text-right font-medium ${t.amount_minor < 0 ? 'text-heading' : 'text-primary'}`}>
                  {formatMoney(t.amount_minor, currency)}
                </td>
                <td className="px-4 py-2.5 text-right">
                  <button onClick={() => handleDelete(t.id)} className="text-xs text-muted hover:text-[var(--color-overspend)]">
                    Delete
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="space-y-3 md:hidden">
        {transactions === null && !loadError &&
          [1, 2, 3, 4, 5].map((i) => <Skeleton key={i} className="h-20 w-full rounded-xl" />)}
        {transactions?.length === 0 && (
          <p className="card px-4 py-8 text-center text-sm text-muted">No transactions match these filters.</p>
        )}
        {transactions?.map((t) => (
          <div key={t.id} className="card space-y-2 p-4">
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <p className="truncate text-sm font-medium text-heading">{t.description}</p>
                <p className="text-xs text-secondary">{formatDate(t.date)}</p>
              </div>
              <p className={`money shrink-0 text-sm font-semibold ${t.amount_minor < 0 ? 'text-heading' : 'text-primary'}`}>
                {formatMoney(t.amount_minor, currency)}
              </p>
            </div>
            <div className="flex items-center justify-between gap-2 border-t border-hairline pt-2">
              <select
                value={t.category_id ?? ''}
                onChange={(e) => handleCategoryChange(t.id, e.target.value)}
                className="rounded-md border border-border bg-transparent px-2 py-1 text-xs text-secondary"
              >
                <option value="">Uncategorized</option>
                {categories.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </select>
              <button onClick={() => handleDelete(t.id)} className="text-xs text-muted hover:text-[var(--color-overspend)]">
                Delete
              </button>
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}
