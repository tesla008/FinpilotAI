import { afterEach, describe, expect, it, vi } from 'vitest'
import { AxiosError, AxiosHeaders, type AxiosAdapter, type InternalAxiosRequestConfig } from 'axios'
import { api, setWakeGateEnabled } from './api'

const originalAdapter = api.defaults.adapter

/** Adapter that answers each call with the next status in `statuses`. */
function scriptedAdapter(statuses: number[]) {
  const calls: InternalAxiosRequestConfig[] = []
  const adapter: AxiosAdapter = async (config) => {
    calls.push(config)
    const status = statuses[Math.min(calls.length - 1, statuses.length - 1)]
    const response = { data: { ok: status < 400 }, status, statusText: '', headers: {}, config }
    if (status >= 400) {
      throw new AxiosError('failed', String(status), config, null, { ...response, headers: new AxiosHeaders() })
    }
    return response
  }
  return { adapter, calls }
}

describe('gateway retries (Netlify proxy cold starts)', () => {
  afterEach(() => {
    api.defaults.adapter = originalAdapter
    setWakeGateEnabled(false)
    vi.useRealTimers()
  })

  it('retries a GET that hit a gateway timeout until the backend answers', async () => {
    vi.useFakeTimers()
    const { adapter, calls } = scriptedAdapter([504, 502, 200])
    api.defaults.adapter = adapter

    const pending = api.get('/categories')
    await vi.runAllTimersAsync()
    const res = await pending

    expect(res.status).toBe(200)
    expect(calls).toHaveLength(3)
  })

  it('gives up after a bounded number of retries', async () => {
    vi.useFakeTimers()
    const { adapter, calls } = scriptedAdapter([504])
    api.defaults.adapter = adapter

    const pending = api.get('/categories').catch((e: AxiosError) => e.response?.status)
    await vi.runAllTimersAsync()

    expect(await pending).toBe(504)
    expect(calls).toHaveLength(4) // first try + 3 retries
  })

  it('never replays a POST, which could create something twice', async () => {
    const { adapter, calls } = scriptedAdapter([504])
    api.defaults.adapter = adapter

    const status = await api.post('/transactions', {}).catch((e: AxiosError) => e.response?.status)

    expect(status).toBe(504)
    expect(calls).toHaveLength(1)
  })

  it('does not retry ordinary client errors', async () => {
    const { adapter, calls } = scriptedAdapter([404])
    api.defaults.adapter = adapter

    const status = await api.get('/categories').catch((e: AxiosError) => e.response?.status)

    expect(status).toBe(404)
    expect(calls).toHaveLength(1)
  })
})

describe('waking the backend before writes (production proxy)', () => {
  afterEach(() => {
    api.defaults.adapter = originalAdapter
    setWakeGateEnabled(false)
    vi.useRealTimers()
  })

  it('holds a POST until /health answers, retrying the health check through a cold start', async () => {
    vi.useFakeTimers()
    setWakeGateEnabled(true)
    const calls: string[] = []
    let healthAttempts = 0
    api.defaults.adapter = async (config) => {
      calls.push(`${config.method} ${config.url}`)
      if (config.url === '/health' && ++healthAttempts < 3) {
        throw new AxiosError('asleep', '504', config, null, {
          data: null, status: 504, statusText: '', headers: new AxiosHeaders(), config,
        })
      }
      return { data: {}, status: 200, statusText: '', headers: {}, config }
    }

    const pending = api.post('/api/demo/try')
    await vi.runAllTimersAsync()
    const res = await pending

    expect(res.status).toBe(200)
    expect(calls).toEqual(['get /health', 'get /health', 'get /health', 'post /api/demo/try'])
  })

  it('checks /health once, then sends later writes straight through', async () => {
    setWakeGateEnabled(true)
    const { adapter, calls } = scriptedAdapter([200])
    api.defaults.adapter = adapter

    await api.post('/transactions', {})
    await api.post('/goals', {})

    expect(calls.map((c) => c.url)).toEqual(['/health', '/transactions', '/goals'])
  })

  it('never delays reads', async () => {
    setWakeGateEnabled(true)
    const { adapter, calls } = scriptedAdapter([200])
    api.defaults.adapter = adapter

    await api.get('/categories')

    expect(calls.map((c) => c.url)).toEqual(['/categories'])
  })
})
