import { screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { makeAuth, renderApp, useLanguage } from '../../test/utils'
import { AppLayout } from './AppLayout'

vi.mock('../../api/services')

const open = (route: string) =>
  renderApp(
    <Routes>
      <Route element={<AppLayout />}>
        <Route path="*" element={<p>page</p>} />
      </Route>
    </Routes>,
    { route, auth: makeAuth() },
  )

const activeItems = () =>
  screen
    .getAllByRole('link')
    .filter((a) => a.getAttribute('aria-current') === 'page' && a.closest('nav'))
    .map((a) => a.getAttribute('href'))

beforeEach(async () => {
  vi.resetAllMocks()
  await useLanguage('ar')
})

describe('sidebar highlights only the current route', () => {
  it.each([
    ['/', '/'],
    ['/docs', '/docs'],
    ['/invoices', '/invoices'],
    ['/invoices/abc-123', '/invoices'], // a detail page keeps its list active
    ['/onboarding', '/onboarding'],
    ['/onboarding/2', '/onboarding'],
    ['/billing', '/billing'],
    ['/settings', '/settings'],
  ])('at %s only %s is active', (route, expected) => {
    open(route)
    // the sidebar is rendered twice in the DOM only when the mobile drawer is open; here it is the desktop one
    expect([...new Set(activeItems())]).toEqual([expected])
  })

  it('the onboarding item is not active (nor styled as active) on other pages', () => {
    open('/docs')
    const onboarding = screen.getAllByRole('link', { name: 'الربط مع الهيئة' })[0]
    expect(onboarding).not.toHaveAttribute('aria-current')
    const classes = onboarding.className.split(' ') // exact tokens: 'hover:bg-white/10' is fine, 'bg-accent-700' is the active style
    expect(classes).not.toContain('bg-accent-700')
    expect(classes).not.toContain('bg-white')
  })
})
