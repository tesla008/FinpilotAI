import type { ReactNode } from 'react'
import { motion } from 'framer-motion'
import { CountUp } from './CountUp'
import { Skeleton } from './Skeleton'

interface StatTileProps {
  label: string
  value: number | null
  formatter: (n: number) => string
  delta?: { pct: number; label: string } | null
  tone?: 'default' | 'accent'
  /** 24×24 stroke-icon path(s), drawn in the tile's top-right chip. */
  icon?: ReactNode
}

export function StatTile({ label, value, formatter, delta, tone = 'default', icon }: StatTileProps) {
  const isLoading = value === null
  const accent = tone === 'accent'

  return (
    <motion.div
      className={`relative overflow-hidden p-5 ${
        accent
          ? 'rounded-md bg-gradient-to-br from-primary to-mesh-violet text-white shadow-[var(--shadow-primary)]'
          : 'card'
      }`}
      whileHover={{ y: -3 }}
      transition={{ type: 'spring', stiffness: 300, damping: 22 }}
    >
      {/* Soft highlight in the accent tile's corner — depth without a second colour. */}
      {accent && <div className="pointer-events-none absolute -top-12 -right-10 h-36 w-36 rounded-full bg-white/15 blur-2xl" />}

      <div className="relative flex items-start justify-between gap-3">
        <p className={`text-xs font-medium tracking-wide uppercase ${accent ? 'text-white/75' : 'text-muted'}`}>{label}</p>
        {icon && (
          <span
            className={`flex h-8 w-8 flex-none items-center justify-center rounded-sm ${
              accent ? 'bg-white/15 text-white' : 'bg-primary-soft text-primary'
            }`}
          >
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              {icon}
            </svg>
          </span>
        )}
      </div>

      {isLoading ? (
        <Skeleton className={`mt-2 h-9 w-32 ${accent ? 'opacity-30' : ''}`} />
      ) : (
        <p className={`money font-heading relative mt-1 text-3xl font-semibold ${accent ? 'text-white' : 'text-heading'}`}>
          <CountUp value={value} formatter={formatter} />
        </p>
      )}

      {delta && !isLoading && (
        <p
          className={`money relative mt-3 inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-xs font-semibold ${
            accent
              ? 'bg-white/15 text-white'
              : delta.pct >= 0
                ? 'bg-primary-soft text-primary'
                : 'bg-overspend-soft text-overspend-ink'
          }`}
        >
          {delta.pct >= 0 ? '↑' : '↓'} {Math.abs(delta.pct).toFixed(1)}% {delta.label}
        </p>
      )}
    </motion.div>
  )
}
