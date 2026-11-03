import axios, { type AxiosError, type InternalAxiosRequestConfig } from 'axios'
import { langStore, orgStore, tokens } from '../lib/storage'

declare module 'axios' {
  interface AxiosRequestConfig {
    /** Do not try to refresh the token when this request answers 401 (login, refresh itself). */
    _skipRefresh?: boolean
    _retried?: boolean
  }
}

export const API_BASE: string = (import.meta.env.VITE_API_BASE_URL ?? 'http://127.0.0.1:8000').replace(/\/$/, '')

export const api = axios.create({ baseURL: `${API_BASE}/api/v1`, timeout: 120_000 })

let onAuthFailure: (() => void) | null = null
/** Called when the session cannot be refreshed any more (the app sends the user to the login page). */
export function setAuthFailureHandler(handler: (() => void) | null) {
  onAuthFailure = handler
}

// --- Requests: JWT, the organization header and the language ------------------------------------------
api.interceptors.request.use((config: InternalAxiosRequestConfig) => {
  const access = tokens.getAccess()
  if (access && !config._skipRefresh) config.headers.set('Authorization', `Bearer ${access}`)
  const org = orgStore.get()
  if (org) config.headers.set('X-Organization-ID', org)
  config.headers.set('Accept-Language', langStore.get() === 'en' ? 'en' : 'ar')
  return config
})

// --- Responses: one shared refresh for any number of simultaneous 401s ----------------------------------
let refreshing: Promise<string> | null = null

async function refreshAccessToken(): Promise<string> {
  const refresh = tokens.getRefresh()
  if (!refresh) throw new Error('no refresh token')
  const { data } = await api.post<{ access: string; refresh?: string }>('/auth/refresh/', { refresh }, { _skipRefresh: true })
  tokens.set(data.access, data.refresh) // the refresh token is rotated only if the backend says so
  return data.access
}

api.interceptors.response.use(
  (response) => response,
  async (error: AxiosError) => {
    const original = error.config
    if (error.response?.status !== 401 || !original || original._skipRefresh || original._retried || !tokens.getRefresh()) {
      return Promise.reject(error)
    }
    original._retried = true
    try {
      refreshing ??= refreshAccessToken().finally(() => {
        refreshing = null
      })
      const access = await refreshing
      original.headers.set('Authorization', `Bearer ${access}`)
      return api(original)
    } catch {
      tokens.clear()
      onAuthFailure?.()
      return Promise.reject(error)
    }
  },
)
