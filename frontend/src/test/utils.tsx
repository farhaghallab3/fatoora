import type { ReactElement } from 'react'
import { render } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import '../i18n'
import i18n from '../i18n'
import { AuthContext, type AuthState } from '../auth/context'
import { ToastProvider } from '../components/ui/ToastProvider'
import type { MeOrganization, Role } from '../api/types'

export function makeAuth(role: Role = 'owner', overrides: Partial<AuthState> = {}): AuthState {
  const organization: MeOrganization = {
    id: 1,
    name: 'Acme',
    name_ar: 'أكمي',
    vat_number: '300000000000003',
    environment: 'sandbox',
    role,
    can_write: role !== 'viewer',
  }
  return {
    status: 'authenticated',
    me: { user: { id: 1, email: 'owner@acme.sa', first_name: '', last_name: '' }, organizations: [organization], current_organization_id: 1 },
    organization,
    canWrite: role !== 'viewer',
    login: async () => undefined,
    register: async () => undefined,
    logout: () => undefined,
    switchOrganization: async () => undefined,
    reloadMe: async () => undefined,
    ...overrides,
  }
}

export function renderApp(ui: ReactElement, { route = '/', auth = makeAuth() }: { route?: string; auth?: AuthState } = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } } })
  return {
    client,
    ...render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={[route]}>
          <ToastProvider>
            <AuthContext.Provider value={auth}>{ui}</AuthContext.Provider>
          </ToastProvider>
        </MemoryRouter>
      </QueryClientProvider>,
    ),
  }
}

export async function useLanguage(lang: 'ar' | 'en') {
  await i18n.changeLanguage(lang)
}
