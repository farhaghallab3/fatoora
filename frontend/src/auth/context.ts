import { createContext } from 'react'
import type { Me, MeOrganization, RegisterInput } from '../api/types'

export interface AuthState {
  /** `loading` until we know whether the stored tokens are still good. */
  status: 'loading' | 'authenticated' | 'anonymous'
  me: Me | null
  organization: MeOrganization | null
  /** Owner / admin: may change data. Viewers only read. */
  canWrite: boolean
  login: (email: string, password: string) => Promise<void>
  register: (input: RegisterInput) => Promise<void>
  logout: () => void
  switchOrganization: (id: number) => Promise<void>
  reloadMe: () => Promise<void>
}

export const AuthContext = createContext<AuthState | null>(null)
