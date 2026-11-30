import axios, { type AxiosError, type InternalAxiosRequestConfig } from 'axios'

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000'

// withCredentials so the httpOnly session cookies (set by the backend on
// /api/auth/*) are sent with every request.
export const api = axios.create({ baseURL: API_BASE_URL, withCredentials: true })

type RetriableConfig = InternalAxiosRequestConfig & { _retried?: boolean; _gatewayRetries?: number }

// In production every request goes through Netlify's /backend proxy, which
// gives up after 26 seconds — shorter than the Render free tier takes to wake
// from sleep. The backend keeps booting regardless, so a read that hit that
// cut-off (or a gateway error while it starts) is simply retried. Only GETs:
// replaying a POST could create something twice.
const GATEWAY_RETRY_STATUSES = new Set([502, 503, 504])
const MAX_GATEWAY_RETRIES = 3
const GATEWAY_RETRY_DELAY_MS = 2000

function isRetriableGatewayFailure(error: AxiosError, config: RetriableConfig): boolean {
  if ((config.method ?? 'get').toLowerCase() !== 'get') return false
  if ((config._gatewayRetries ?? 0) >= MAX_GATEWAY_RETRIES) return false
  // No response at all means the connection dropped, not that the server answered.
  return !error.response || GATEWAY_RETRY_STATUSES.has(error.response.status)
}

// POSTs (sign in, sign up, "Try demo", saving a transaction) can't be replayed,
// so instead they wait until the backend is awake before being sent at all.
// One shared /health check does the waking (its GET gets the retries above);
// once it has answered, later requests go straight through. Only needed behind
// the production proxy — a local backend is never asleep.
let wakeGateEnabled = API_BASE_URL.startsWith('/')
let backendAwake: Promise<void> | null = null

export function wakeBackend(): Promise<void> {
  if (!backendAwake) {
    backendAwake = api
      .get('/health')
      .then(() => undefined)
      .catch(() => {
        // Still unreachable after the retries: let the next request try again,
        // and send this one anyway so its own error reaches the user.
        backendAwake = null
      })
  }
  return backendAwake ?? Promise.resolve()
}

/** Test hook: the gate is off by default outside the production proxy. */
export function setWakeGateEnabled(enabled: boolean) {
  wakeGateEnabled = enabled
  backendAwake = null
}

api.interceptors.request.use(async (config) => {
  const isRead = (config.method ?? 'get').toLowerCase() === 'get'
  if (wakeGateEnabled && !isRead) await wakeBackend()
  return config
})

// Access tokens are short-lived (15 min) by design. Rather than make every
// page handle "my session just expired mid-use", a 401 triggers one silent
// refresh attempt and replays the original request — concurrent 401s queue
// behind a single refresh call instead of each firing their own.
let refreshPromise: Promise<boolean> | null = null

async function refreshSession(): Promise<boolean> {
  if (!refreshPromise) {
    refreshPromise = api
      .post('/api/auth/refresh')
      .then(() => true)
      .catch(() => false)
      .finally(() => {
        refreshPromise = null
      })
  }
  return refreshPromise
}

api.interceptors.response.use(
  (res) => res,
  async (error: AxiosError) => {
    const config = error.config as RetriableConfig | undefined
    const isAuthEndpoint = config?.url?.startsWith('/api/auth/')

    if (config && axios.isAxiosError(error) && error.code !== 'ERR_CANCELED' && isRetriableGatewayFailure(error, config)) {
      config._gatewayRetries = (config._gatewayRetries ?? 0) + 1
      await new Promise((resolve) => setTimeout(resolve, GATEWAY_RETRY_DELAY_MS))
      return api(config)
    }

    if (error.response?.status === 401 && config && !config._retried && !isAuthEndpoint) {
      config._retried = true
      const refreshed = await refreshSession()
      if (refreshed) return api(config)
    }

    return Promise.reject(error)
  },
)
