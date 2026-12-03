import { useEffect, useState } from 'react'

/** True once `active` has stayed true for `delayMs` — for "this is taking a
 * while" hints that shouldn't flash on fast responses. */
export function useSlowHint(active: boolean, delayMs = 4000): boolean {
  const [slow, setSlow] = useState(false)

  useEffect(() => {
    if (!active) {
      setSlow(false)
      return
    }
    const timer = setTimeout(() => setSlow(true), delayMs)
    return () => clearTimeout(timer)
  }, [active, delayMs])

  return slow
}

/** The free hosting plan puts the backend to sleep when it's idle. */
export const SERVER_WAKING_HINT =
  'Waking up the server — on the free hosting plan this can take up to a minute after a quiet spell.'
