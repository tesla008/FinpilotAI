import { afterEach, describe, expect, it, vi } from 'vitest'
import { AxiosError, AxiosHeaders, type AxiosAdapter, type InternalAxiosRequestConfig } from 'axios'
import { api } from './api'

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
