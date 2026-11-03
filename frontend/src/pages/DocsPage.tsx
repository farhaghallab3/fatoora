import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { API_BASE } from '../api/client'
import { Card, CardHeader, PageHeader } from '../components/ui/Card'
import { TextField } from '../components/ui/Field'
import { CodeBlock } from '../components/ui/CodeBlock'
import { csharpSample, curlSample, phpSample, pythonSample, sampleInvoice, statusSample, webhookPhp, webhookPython } from '../features/docs/snippets'
import { toDateInput } from '../lib/format'

type Tab = 'curl' | 'php' | 'csharp' | 'python'

function Tabs<T extends string>({ tabs, value, onChange, label }: { tabs: { id: T; label: string }[]; value: T; onChange: (id: T) => void; label: string }) {
  return (
    <div role="tablist" aria-label={label} className="mb-3 inline-flex flex-wrap rounded-lg border border-slate-200 bg-white p-1">
      {tabs.map((tab) => (
        <button key={tab.id} role="tab" aria-selected={value === tab.id} onClick={() => onChange(tab.id)} className={`rounded-md px-3 py-1.5 text-sm font-medium ${value === tab.id ? 'bg-accent-700 text-white' : 'text-slate-600 hover:bg-slate-100'}`}>
          {tab.label}
        </button>
      ))}
    </div>
  )
}

export default function DocsPage() {
  const { t } = useTranslation()
  const [baseUrl, setBaseUrl] = useState(API_BASE)
  const [apiKey, setApiKey] = useState('')
  const [tab, setTab] = useState<Tab>('curl')
  const [hookTab, setHookTab] = useState<'php' | 'python'>('php')

  const key = apiKey.trim() || 'YOUR_API_KEY'
  const invoice = sampleInvoice(toDateInput(new Date()))
  const samples: Record<Tab, string> = {
    curl: curlSample(baseUrl, key, invoice),
    php: phpSample(baseUrl, key, invoice),
    csharp: csharpSample(baseUrl, key, invoice),
    python: pythonSample(baseUrl, key, invoice),
  }
  const notes = t('docs.send.notes', { returnObjects: true }) as string[]

  return (
    <>
      <PageHeader title={t('docs.title')} description={t('docs.description')} />
      <div className="space-y-6">
        <Card>
          <CardHeader title={t('docs.setup.title')} />
          <div className="grid gap-4 p-5 sm:grid-cols-2">
            <TextField label={t('docs.setup.baseUrl')} ltr value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} />
            <TextField label={t('docs.setup.apiKey')} ltr placeholder="fc_test_…" value={apiKey} onChange={(e) => setApiKey(e.target.value)} hint={<>{t('docs.setup.apiKeyHint')} <Link to="/keys" className="font-semibold text-accent-700 underline">{t('docs.setup.getKey')}</Link></>} autoComplete="off" />
          </div>
        </Card>

        <Card>
          <CardHeader title={t('docs.send.title')} description={t('docs.send.intro')} />
          <div className="p-5">
            <ul className="mb-4 list-disc space-y-1 ps-5 text-sm text-slate-600">{Array.isArray(notes) && notes.map((n) => <li key={n}>{n}</li>)}</ul>
            <Tabs
              label={t('docs.send.title')}
              value={tab}
              onChange={setTab}
              tabs={[{ id: 'curl', label: t('docs.send.curl') }, { id: 'php', label: t('docs.send.php') }, { id: 'csharp', label: t('docs.send.csharp') }, { id: 'python', label: t('docs.send.python') }]}
            />
            <CodeBlock code={samples[tab]} label={tab} />
          </div>
        </Card>

        <Card>
          <CardHeader title={t('docs.status.title')} description={t('docs.status.intro')} />
          <div className="space-y-3 p-5">
            <CodeBlock code={statusSample(baseUrl, key)} label="curl" />
            <p className="text-sm text-slate-600">{t('docs.status.states')}</p>
          </div>
        </Card>

        <Card>
          <CardHeader title={t('docs.webhooks.title')} description={t('docs.webhooks.intro')} actions={<Link to="/webhooks" className="text-sm font-medium text-accent-700 underline">{t('docs.webhooks.manage')}</Link>} />
          <div className="p-5">
            <Tabs label={t('docs.webhooks.title')} value={hookTab} onChange={setHookTab} tabs={[{ id: 'php', label: t('docs.webhooks.php') }, { id: 'python', label: t('docs.webhooks.python') }]} />
            <CodeBlock code={hookTab === 'php' ? webhookPhp : webhookPython} label={hookTab} />
          </div>
        </Card>
      </div>
    </>
  )
}
