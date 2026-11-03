import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { setAuthFailureHandler } from '../api/client'
import * as services from '../api/services'
import type { Me, RegisterInput } from '../api/types'
import { orgStore, tokens } from '../lib/storage'
import { AuthContext, type AuthState } from './context'

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient()
  const [me, setMe] = useState<Me | null>(null)
  const [status, setStatus] = useState<AuthState['status']>(tokens.getAccess() ? 'loading' : 'anonymous')

  const applyMe = useCallback((next: Me) => {
    // Remember the organization the backend resolved so every request carries the same X-Organization-ID.
    orgStore.set(next.current_organization_id)
    setMe(next)
    setStatus('authenticated')
  }, [])

  const reloadMe = useCallback(async () => {
    applyMe(await services.getMe())
  }, [applyMe])

  const logout = useCallback(() => {
    tokens.clear()
    orgStore.set(null)
    queryClient.clear()
    setMe(null)
    setStatus('anonymous')
  }, [queryClient])

  // A session that cannot be refreshed any more ends here (see api/client.ts).
  useEffect(() => {
    setAuthFailureHandler(logout)
    return () => setAuthFailureHandler(null)
  }, [logout])

  useEffect(() => {
    if (!tokens.getAccess()) return
    let cancelled = false
    services
      .getMe()
      .then((next) => !cancelled && applyMe(next))
      .catch(() => {
        if (!cancelled) setStatus('anonymous') // the tokens are unusable (the refresh already failed and cleared them)
      })
    return () => {
      cancelled = true
    }
  }, [applyMe])

  const login = useCallback(
    async (email: string, password: string) => {
      const pair = await services.login(email, password)
      tokens.set(pair.access, pair.refresh)
      orgStore.set(null)
      await reloadMe()
    },
    [reloadMe],
  )

  const register = useCallback(
    async (input: RegisterInput) => {
      const result = await services.register(input)
      tokens.set(result.access, result.refresh)
      orgStore.set(null)
      await reloadMe()
    },
    [reloadMe],
  )

  const switchOrganization = useCallback(
    async (id: number) => {
      orgStore.set(id)
      queryClient.clear()
      await reloadMe()
    },
    [queryClient, reloadMe],
  )

  const value = useMemo<AuthState>(() => {
    const organization = me?.organizations.find((o) => o.id === me.current_organization_id) ?? me?.organizations[0] ?? null
    return {
      status,
      me,
      organization,
      canWrite: organization?.can_write ?? false,
      login,
      register,
      logout,
      switchOrganization,
      reloadMe,
    }
  }, [status, me, login, register, logout, switchOrganization, reloadMe])

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
