// localStorage access that never throws (private mode, blocked storage, tests).
const read = (key: string): string | null => {
  try {
    return localStorage.getItem(key)
  } catch {
    return null
  }
}
const write = (key: string, value: string | null) => {
  try {
    if (value === null) localStorage.removeItem(key)
    else localStorage.setItem(key, value)
  } catch {
    /* storage unavailable: the session just will not survive a reload */
  }
}

export const KEYS = { access: 'fc_access', refresh: 'fc_refresh', org: 'fc_org', lang: 'fc_lang' } as const

export const tokens = {
  getAccess: () => read(KEYS.access),
  getRefresh: () => read(KEYS.refresh),
  set(access: string, refresh?: string | null) {
    write(KEYS.access, access)
    if (refresh) write(KEYS.refresh, refresh)
  },
  clear() {
    write(KEYS.access, null)
    write(KEYS.refresh, null)
  },
}

export const orgStore = {
  get: () => read(KEYS.org),
  set: (id: number | string | null) => write(KEYS.org, id === null ? null : String(id)),
}

export const langStore = {
  get: () => read(KEYS.lang),
  set: (lang: string) => write(KEYS.lang, lang),
}
