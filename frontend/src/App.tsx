import { lazy, Suspense, type ReactNode } from 'react'
import { Link, Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { useAuth } from './auth/useAuth'
import { AppLayout } from './components/layout/AppLayout'
import { Spinner } from './components/ui/Button'
import { EmptyState } from './components/ui/Card'
import LoginPage from './pages/LoginPage'

// Every screen after login is loaded on demand, so the first paint (the login page) stays small.
const RegisterPage = lazy(() => import('./pages/RegisterPage'))
const DashboardPage = lazy(() => import('./pages/DashboardPage'))
const InvoicesPage = lazy(() => import('./pages/InvoicesPage'))
const InvoiceDetailPage = lazy(() => import('./pages/InvoiceDetailPage'))
const UnitsPage = lazy(() => import('./pages/UnitsPage'))
const OnboardingPage = lazy(() => import('./pages/OnboardingPage'))
const ApiKeysPage = lazy(() => import('./pages/ApiKeysPage'))
const WebhooksPage = lazy(() => import('./pages/WebhooksPage'))
const DocsPage = lazy(() => import('./pages/DocsPage'))
const BillingPage = lazy(() => import('./pages/BillingPage'))
const SettingsPage = lazy(() => import('./pages/SettingsPage'))

function FullScreenSpinner() {
  return (
    <div className="flex min-h-[40vh] items-center justify-center text-accent-700">
      <Spinner className="size-8" />
    </div>
  )
}

function Protected() {
  const { status } = useAuth()
  const location = useLocation()
  if (status === 'loading') return <FullScreenSpinner />
  if (status === 'anonymous') return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />
  return <AppLayout />
}

/** Login / register are for signed-out users. `to` is where a signed-in user is sent: a user who has just registered
 * lands on the onboarding wizard, a returning one on the home page. */
function PublicOnly({ children, to = '/' }: { children: ReactNode; to?: string }) {
  const { status } = useAuth()
  if (status === 'authenticated') return <Navigate to={to} replace />
  return <>{children}</>
}

function NotFound() {
  const { t } = useTranslation()
  return (
    <EmptyState
      title={t('common.notFound.title')}
      body={t('common.notFound.body')}
      action={
        <Link to="/" className="text-sm font-medium text-accent-700 underline">
          {t('common.notFound.home')}
        </Link>
      }
    />
  )
}

export function App() {
  return (
    <Suspense fallback={<FullScreenSpinner />}>
      <Routes>
        <Route path="/login" element={<PublicOnly><LoginPage /></PublicOnly>} />
        <Route path="/register" element={<PublicOnly to="/onboarding"><RegisterPage /></PublicOnly>} />
        <Route element={<Protected />}>
          <Route index element={<DashboardPage />} />
          <Route path="invoices" element={<InvoicesPage />} />
          <Route path="invoices/:uuid" element={<InvoiceDetailPage />} />
          <Route path="units" element={<UnitsPage />} />
          <Route path="onboarding" element={<OnboardingPage />} />
          <Route path="onboarding/:unitId" element={<OnboardingPage />} />
          <Route path="keys" element={<ApiKeysPage />} />
          <Route path="webhooks" element={<WebhooksPage />} />
          <Route path="docs" element={<DocsPage />} />
          <Route path="billing" element={<BillingPage />} />
          <Route path="settings" element={<SettingsPage />} />
          <Route path="*" element={<NotFound />} />
        </Route>
      </Routes>
    </Suspense>
  )
}
