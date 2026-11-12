import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { AnimatePresence, motion } from 'framer-motion'
import { useFino } from '../context/FinoContext'

const SHELL_CLASS =
  'flex min-w-[45%] flex-1 items-center gap-2.5 rounded-md border border-border bg-card px-4 py-3 text-sm font-medium text-heading lg:whitespace-nowrap shadow-[var(--shadow-card-sm)] hover:-translate-y-0.5 hover:border-primary-border hover:bg-primary-soft hover:shadow-[var(--shadow-card)] sm:min-w-0'

function ActionButton({ onClick, label, icon }: { onClick: () => void; label: string; icon: React.ReactNode }) {
  return (
    <button type="button" onClick={onClick} className={SHELL_CLASS}>
      {icon}
      {label}
    </button>
  )
}

const iconProps = {
  width: 18,
  height: 18,
  viewBox: '0 0 24 24',
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: 1.75,
  strokeLinecap: 'round' as const,
  strokeLinejoin: 'round' as const,
}

const ADD_OPTIONS = [
  { to: '/transactions?openAdd=1', title: 'Enter manually', hint: 'Type in a single expense or income' },
  { to: '/import?mode=csv', title: 'Upload a CSV statement', hint: 'A bank export — we read the columns for you' },
  { to: '/import?mode=screenshot', title: 'Scan a screenshot', hint: 'UPI, SMS, receipt, or a statement image' },
]

/** One entry point for the three ways to add transactions. */
function AddTransactionMenu() {
  const [open, setOpen] = useState(false)
  const rootRef = useRef<HTMLDivElement>(null)
  const buttonRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    if (!open) return
    function onPointerDown(e: PointerEvent) {
      if (!rootRef.current?.contains(e.target as Node)) setOpen(false)
    }
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === 'Escape') {
        setOpen(false)
        buttonRef.current?.focus()
      }
    }
    document.addEventListener('pointerdown', onPointerDown)
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('pointerdown', onPointerDown)
      document.removeEventListener('keydown', onKeyDown)
    }
  }, [open])

  return (
    <div ref={rootRef} className="relative min-w-[45%] flex-1 sm:min-w-0">
      <button
        ref={buttonRef}
        type="button"
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className={`${SHELL_CLASS} w-full`}
      >
        <svg {...iconProps} className="text-primary">
          <path d="M12 5v14M5 12h14" />
        </svg>
        Add transaction
        <svg {...iconProps} width={14} height={14} className={`ml-auto text-muted transition-transform ${open ? 'rotate-180' : ''}`}>
          <path d="M6 9l6 6 6-6" />
        </svg>
      </button>

      <AnimatePresence>
        {open && (
          <motion.div
            role="menu"
            className="absolute top-full left-0 z-20 mt-2 w-[min(18rem,calc(100vw-2rem))] origin-top-left rounded-md border border-border bg-card p-1.5 shadow-[var(--shadow-card-hover)]"
            initial={{ opacity: 0, scale: 0.96, y: -6 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.97, y: -4 }}
            transition={{ duration: 0.18, ease: [0.16, 1, 0.3, 1] }}
          >
            {ADD_OPTIONS.map((option) => (
              <Link
                key={option.to}
                to={option.to}
                role="menuitem"
                onClick={() => setOpen(false)}
                className="block rounded-sm px-3 py-2.5 hover:bg-primary-soft focus:bg-primary-soft focus:outline-none"
              >
                <div className="text-sm font-semibold text-heading">{option.title}</div>
                <div className="mt-0.5 text-xs text-muted">{option.hint}</div>
              </Link>
            ))}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}

/** The dashboard's fast paths: add a transaction (manually, from a CSV
 * statement, or from a screenshot — one menu) or ask Fino. */
export function QuickActions() {
  const { openPanel } = useFino()

  return (
    <div className="flex flex-wrap gap-3">
      <AddTransactionMenu />
      <ActionButton
        onClick={openPanel}
        label="Ask Fino"
        icon={
          <svg {...iconProps} className="text-primary">
            <path d="M12 3a7 7 0 00-7 7c0 2.4 1.2 4.5 3 5.8V19a1 1 0 001 1h6a1 1 0 001-1v-3.2c1.8-1.3 3-3.4 3-5.8a7 7 0 00-7-7z" />
            <path d="M10 21h4" />
          </svg>
        }
      />
    </div>
  )
}
