import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import ApiKeysPage from '../../pages/ApiKeysPage'
import WebhooksPage from '../../pages/WebhooksPage'
import type { APIKey } from '../../api/types'
import { makeAuth, renderApp, useLanguage } from '../../test/utils'
import { ShowOnceModal } from './ShowOnceModal'

vi.mock('../../api/services')
import * as services from '../../api/services'

const KEY = 'fc_test_AbCdEfGh_1234567890SECRETSECRETSECRET'

const row = (over: Partial<APIKey> = {}): APIKey => ({ id: 1, name: 'ERP', mode: 'test', prefix: 'fc_test_AbCdEfGh', is_active: true, last_used_at: null, created_at: '2026-11-01T10:00:00Z', ...over })

beforeEach(async () => {
  await useLanguage('en')
})

describe('ShowOnceModal', () => {
  it('shows the secret with a clear warning, and copying puts it on the clipboard', async () => {
    const user = userEvent.setup()
    renderApp(<ShowOnceModal title="Key created" secretLabel="API key" secret={KEY} onClose={() => undefined} />)
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    expect(screen.getByTestId('secret-value')).toHaveTextContent(KEY)
    expect(screen.getByRole('alert')).toHaveTextContent(/will not show it again/i)
    await user.click(screen.getByRole('button', { name: 'Copy' }))
    expect(await navigator.clipboard.readText()).toBe(KEY)
    expect(await screen.findByRole('button', { name: 'Copied' })).toBeInTheDocument()
  })

  it('cannot be closed by Escape or by clicking outside, and needs an explicit confirmation', async () => {
    const onClose = vi.fn()
    const user = userEvent.setup()
    renderApp(<ShowOnceModal title="Key created" secretLabel="API key" secret={KEY} onClose={onClose} />)
    await user.keyboard('{Escape}')
    await user.click(document.querySelector('.fixed.inset-0')!)
    expect(onClose).not.toHaveBeenCalled()

    const done = screen.getByRole('button', { name: 'Done, close' })
    expect(done).toBeDisabled()
    await user.click(screen.getByRole('checkbox'))
    expect(done).toBeEnabled()
    await user.click(done)
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('is announced in Arabic with the Arabic warning', async () => {
    await useLanguage('ar')
    renderApp(<ShowOnceModal title="تم إنشاء المفتاح" secretLabel="مفتاح الـ API" secret={KEY} onClose={() => undefined} />)
    expect(screen.getByRole('alert')).toHaveTextContent('لن نعرضه مرة أخرى')
    expect(screen.getByRole('button', { name: 'تم، أغلق النافذة' })).toBeDisabled()
  })
})

describe('API keys page: the key is shown ONCE', () => {
  it('create -> the full key appears in the modal only; after confirming it is gone and the list only has the prefix', async () => {
    const created = { ...row({ id: 2, name: 'New key' }), key: KEY }
    vi.mocked(services.listApiKeys).mockResolvedValueOnce([]).mockResolvedValue([row({ id: 2, name: 'New key' })])
    vi.mocked(services.createApiKey).mockResolvedValue(created)
    const user = userEvent.setup()
    renderApp(<ApiKeysPage />)

    await user.click(await screen.findByRole('button', { name: 'Create your first key' }))
    await user.type(screen.getByLabelText('Key name'), 'New key')
    await user.click(screen.getByRole('button', { name: 'Create' }))

    await waitFor(() => expect(services.createApiKey).toHaveBeenCalledWith('New key'))
    expect(await screen.findByTestId('secret-value')).toHaveTextContent(KEY)

    await user.click(screen.getByRole('checkbox'))
    await user.click(screen.getByRole('button', { name: 'Done, close' }))

    await waitFor(() => expect(screen.queryByTestId('secret-value')).not.toBeInTheDocument())
    expect(document.body).not.toHaveTextContent(KEY) // nowhere in the page any more
    expect(await screen.findByText('New key')).toBeInTheDocument()
    expect(screen.getByText('fc_test_AbCdEfGh…')).toBeInTheDocument() // only the prefix
  })

  it('revoking needs a confirmation', async () => {
    vi.mocked(services.listApiKeys).mockResolvedValue([row()])
    vi.mocked(services.revokeApiKey).mockResolvedValue(undefined)
    const user = userEvent.setup()
    renderApp(<ApiKeysPage />)
    await user.click(await screen.findByRole('button', { name: 'Revoke key' }))
    expect(services.revokeApiKey).not.toHaveBeenCalled()
    expect(screen.getByRole('dialog')).toHaveTextContent('stops working immediately')
    await user.click(screen.getByRole('button', { name: 'Yes, revoke it' }))
    await waitFor(() => expect(services.revokeApiKey).toHaveBeenCalledWith(1))
  })

  it('cancelling the confirmation keeps the key', async () => {
    vi.mocked(services.listApiKeys).mockResolvedValue([row()])
    const user = userEvent.setup()
    renderApp(<ApiKeysPage />)
    await user.click(await screen.findByRole('button', { name: 'Revoke key' }))
    await user.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(services.revokeApiKey).not.toHaveBeenCalled()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('viewers see the keys but no write buttons', async () => {
    vi.mocked(services.listApiKeys).mockResolvedValue([row()])
    renderApp(<ApiKeysPage />, { auth: makeAuth('viewer') })
    expect(await screen.findByText('ERP')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Create key' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Revoke key' })).not.toBeInTheDocument()
    expect(screen.getByText(/read-only access/)).toBeInTheDocument()
  })

  it('owners and admins see the write buttons', async () => {
    vi.mocked(services.listApiKeys).mockResolvedValue([row()])
    renderApp(<ApiKeysPage />, { auth: makeAuth('admin') })
    expect(await screen.findByRole('button', { name: 'Create key' })).toBeInTheDocument()
    expect(await screen.findByRole('button', { name: 'Revoke key' })).toBeInTheDocument()
  })
})

describe('Webhooks page: the signing secret is shown once too', () => {
  it('creating a webhook shows the secret in the show-once modal', async () => {
    vi.mocked(services.listWebhooks).mockResolvedValue([])
    vi.mocked(services.createWebhook).mockResolvedValue({ id: 1, url: 'https://x.example.com/h', events: ['invoice.cleared'], description: '', is_active: true, created_at: '2026-11-01T00:00:00Z', secret: 'whsec_TOPSECRET' })
    const user = userEvent.setup()
    renderApp(<WebhooksPage />)
    await user.click(await screen.findByRole('button', { name: 'Add your first webhook' }))
    await user.type(screen.getByLabelText('Receiving URL'), 'https://x.example.com/h')
    await user.click(screen.getByLabelText('ZATCA cleared the invoice'))
    await user.click(screen.getByRole('button', { name: 'Create' }))
    await waitFor(() => expect(services.createWebhook).toHaveBeenCalledWith({ url: 'https://x.example.com/h', description: '', events: ['invoice.cleared'] }))
    expect(await screen.findByTestId('secret-value')).toHaveTextContent('whsec_TOPSECRET')
  })

  it('rejects a URL that is not http(s) before calling the backend', async () => {
    vi.mocked(services.listWebhooks).mockResolvedValue([])
    const user = userEvent.setup()
    renderApp(<WebhooksPage />)
    await user.click(await screen.findByRole('button', { name: 'Add your first webhook' }))
    await user.type(screen.getByLabelText('Receiving URL'), 'not-a-url')
    await user.click(screen.getByRole('button', { name: 'Create' }))
    expect(await screen.findByText('Enter a valid URL starting with https://')).toBeInTheDocument()
    expect(services.createWebhook).not.toHaveBeenCalled()
  })
})
