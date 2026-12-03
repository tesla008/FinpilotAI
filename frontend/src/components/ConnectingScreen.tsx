import { BrandMark } from './BrandMark'
import { SERVER_WAKING_HINT, useSlowHint } from '../lib/useSlowHint'

/** Shown instead of a blank page while the session check is in flight. Usually
 * gone in a blink; if the backend is waking up, it says so after a moment. */
export function ConnectingScreen() {
  const slow = useSlowHint(true, 1500)

  return (
    <div role="status" aria-live="polite" className="flex min-h-screen flex-col items-center justify-center gap-5 bg-canvas px-6 text-center">
      <BrandMark size={32} />
      <svg className="h-6 w-6 animate-spin text-primary" viewBox="0 0 24 24" fill="none" aria-hidden="true">
        <circle cx="12" cy="12" r="9" stroke="currentColor" strokeOpacity="0.25" strokeWidth="3" />
        <path d="M21 12a9 9 0 0 0-9-9" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
      </svg>
      <p className="text-sm font-medium text-heading">Connecting to FinPilot…</p>
      {slow && <p className="max-w-sm text-xs leading-relaxed text-muted">{SERVER_WAKING_HINT}</p>}
    </div>
  )
}
