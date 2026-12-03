// Scheduled Netlify Function: pings the Render backend every 10 minutes so the
// free tier doesn't put it to sleep (waking takes up to a minute, during which
// sign-in and the first page load just wait). Netlify scheduled functions stop
// after 30 seconds; the ping only needs to reach Render to keep it awake, so a
// slow or timed-out answer is fine.
const BACKEND_HEALTH_URL = 'https://finpilotai-l2ir.onrender.com/health'

export default async () => {
  try {
    const res = await fetch(BACKEND_HEALTH_URL, { signal: AbortSignal.timeout(25_000) })
    console.log(`keep-awake: backend answered ${res.status}`)
  } catch (err) {
    console.log(`keep-awake: no answer yet (${err?.name ?? 'error'}) — the ping still wakes it`)
  }
}

export const config = {
  schedule: '*/10 * * * *',
}
