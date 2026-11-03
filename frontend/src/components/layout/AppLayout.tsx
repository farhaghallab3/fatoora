import { useState } from 'react'
import { NavLink, Outlet, useLocation } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { BookOpen, CreditCard, FileText, KeyRound, LayoutDashboard, LogOut, Menu, Rocket, Server, Settings, Webhook, X } from 'lucide-react'
import { useAuth } from '../../auth/useAuth'
import { EnvBadge } from '../ui/StatusBadge'
import { LanguageToggle } from './LanguageToggle'
import { UsageBanner } from './UsageBanner'

const NAV = [
  { to: '/', key: 'dashboard', icon: LayoutDashboard, end: true },
  { to: '/invoices', key: 'invoices', icon: FileText },
  { to: '/units', key: 'units', icon: Server },
  { to: '/keys', key: 'keys', icon: KeyRound },
  { to: '/webhooks', key: 'webhooks', icon: Webhook },
  { to: '/docs', key: 'docs', icon: BookOpen },
  { to: '/billing', key: 'billing', icon: CreditCard },
  { to: '/settings', key: 'settings', icon: Settings },
] as const

export function AppLayout() {
  const { t } = useTranslation()
  const { me, organization, logout, switchOrganization } = useAuth()
  const [open, setOpen] = useState(false)
  const location = useLocation()
  const [openedAt, setOpenedAt] = useState(location.pathname)
  if (open && openedAt !== location.pathname) {
    setOpen(false) // navigating closes the mobile drawer
    setOpenedAt(location.pathname)
  }

  const sidebar = (
    <nav aria-label={t('common.nav.menu')} className="flex h-full flex-col bg-accent-900 text-accent-100">
      <div className="flex h-16 items-center gap-2 px-5 text-lg font-bold text-white">
        <span className="flex size-8 items-center justify-center rounded-lg bg-white/15 text-sm">F</span>
        {t('common.appName')}
      </div>
      <ul className="flex-1 space-y-1 px-3 py-2">
        <li>
          <NavLink
            to="/onboarding"
            className={({ isActive }) =>
              `mb-2 flex items-center gap-3 rounded-lg border border-white/20 px-3 py-2 text-sm font-medium ${isActive ? 'bg-white text-accent-900' : 'bg-white/10 text-white hover:bg-white/20'}`
            }
          >
            <Rocket className="size-4" />
            {t('common.nav.onboarding')}
          </NavLink>
        </li>
        {NAV.map(({ to, key, icon: Icon, ...rest }) => (
          <li key={to}>
            <NavLink
              to={to}
              end={'end' in rest}
              className={({ isActive }) =>
                `flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors ${isActive ? 'bg-accent-700 text-white' : 'text-accent-200 hover:bg-white/10 hover:text-white'}`
              }
            >
              <Icon className="size-4" />
              {t(`common.nav.${key}`)}
            </NavLink>
          </li>
        ))}
      </ul>
      <div className="border-t border-white/10 p-3">
        <button onClick={logout} className="flex w-full items-center gap-3 rounded-lg px-3 py-2 text-sm text-accent-200 hover:bg-white/10 hover:text-white">
          <LogOut className="size-4" />
          {t('common.actions.signOut')}
        </button>
      </div>
    </nav>
  )

  return (
    <div className="min-h-screen">
      <aside className="fixed inset-y-0 start-0 z-30 hidden w-64 lg:block">{sidebar}</aside>
      {open && (
        <div className="fixed inset-0 z-40 lg:hidden">
          <div className="absolute inset-0 bg-slate-900/50" onClick={() => setOpen(false)} />
          <aside className="absolute inset-y-0 start-0 w-72 max-w-[85vw]">
            <button onClick={() => setOpen(false)} aria-label={t('common.nav.closeMenu')} className="absolute end-2 top-3 z-10 rounded-lg p-2 text-white hover:bg-white/10">
              <X className="size-5" />
            </button>
            {sidebar}
          </aside>
        </div>
      )}

      <div className="lg:ps-64">
        <header className="sticky top-0 z-20 flex h-16 items-center gap-3 border-b border-slate-200 bg-white/90 px-4 backdrop-blur sm:px-6">
          <button onClick={() => setOpen(true)} aria-label={t('common.nav.menu')} className="rounded-lg p-2 text-slate-600 hover:bg-slate-100 lg:hidden">
            <Menu className="size-5" />
          </button>
          <div className="flex min-w-0 flex-1 items-center gap-3">
            {me && me.organizations.length > 1 ? (
              <select
                aria-label={t('common.nav.settings')}
                value={organization?.id}
                onChange={(event) => void switchOrganization(Number(event.target.value))}
                className="max-w-[12rem] truncate rounded-lg border border-slate-300 bg-white py-1.5 text-sm font-medium"
              >
                {me.organizations.map((o) => (
                  <option key={o.id} value={o.id}>
                    {o.name}
                  </option>
                ))}
              </select>
            ) : (
              <span className="truncate text-sm font-semibold text-slate-800">{organization?.name}</span>
            )}
            {organization && <EnvBadge environment={organization.environment} />}
          </div>
          <LanguageToggle />
          <div className="hidden text-end leading-tight sm:block">
            <div className="ltr text-sm font-medium text-slate-800">{me?.user.email}</div>
            {organization && <div className="text-xs text-slate-500">{t(`common.roles.${organization.role}`)}</div>}
          </div>
        </header>
        <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6 lg:py-8">
          <UsageBanner />
          <Outlet />
        </main>
      </div>
    </div>
  )
}
