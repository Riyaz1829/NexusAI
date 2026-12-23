import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import Markdown, { defaultUrlTransform } from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { FileDown, FilePlus2, Trash2 } from 'lucide-react'
import { api, download, errorMessage } from '../lib/api'
import { useAuth } from '../lib/auth'
import { date } from '../lib/format'
import type { Dataset, Model, ReportRow } from '../lib/types'
import { PageHeader, SectionTitle } from '../components/ui/Page'
import { Button, IconButton } from '../components/ui/Button'
import { ConfirmDialog } from '../components/ui/Dialog'
import { EmptyState, ErrorState, LoadingBlock, Notice, Tag } from '../components/ui/Feedback'
import { Field, Input, Select } from '../components/ui/Field'
import { useToast } from '../components/ui/Toast'

/** Allow only embedded PNG charts in addition to the default safe URL schemes; raw HTML is never rendered. */
const urlTransform = (url: string) => (/^data:image\/png;base64,[A-Za-z0-9+/=]+$/.test(url) ? url : defaultUrlTransform(url))

export default function ReportsPage() {
  const q = useQuery({ queryKey: ['reports'], queryFn: () => api<ReportRow[]>('/reports') })
  const [open, setOpen] = useState<number | null>(null)
  const current = open ?? q.data?.[0]?.id ?? null
  return (
    <div className="space-y-8 animate-fade-up">
      <PageHeader eyebrow="Reports" title="Reports"
        lede="Markdown and PDF reports assembled from computed results: dataset profiles, model evaluations, cited document answers and agent runs. Every figure and table comes from the same data you see in the app, with its sources listed." />
      <Generator onCreated={setOpen} />
      {q.isLoading ? <LoadingBlock rows={6} /> : q.error ? <ErrorState error={q.error} retry={() => q.refetch()} /> : q.data!.length === 0 ? (
        <EmptyState title="No reports yet">Generate one above, or ask the agents to “produce a report”.</EmptyState>
      ) : (
        <div className="grid gap-10 lg:grid-cols-[320px_minmax(0,1fr)]">
          <ul className="border-t border-rule lg:max-h-[75vh] lg:overflow-auto">
            {q.data!.map((r) => (
              <li key={r.id} className="border-b border-rule">
                <button type="button" onClick={() => setOpen(r.id)} aria-current={r.id === current}
                  className={`block w-full px-2 py-3 text-left transition-colors hover:bg-wash ${r.id === current ? 'bg-petrol-wash' : ''}`}>
                  <div className="flex items-center gap-2"><Tag>{r.kind}</Tag><span className="text-[11.5px] text-ink-3">{date(r.created_at)}</span></div>
                  <div className="mt-1 text-[13.5px] font-medium text-ink">{r.title}</div>
                  <div className="line-clamp-2 text-[12.5px] text-ink-3">{r.summary}</div>
                </button>
              </li>
            ))}
          </ul>
          {current && <ReportView id={current} onDeleted={() => setOpen(null)} />}
        </div>
      )}
    </div>
  )
}

function Generator({ onCreated }: { onCreated: (id: number) => void }) {
  const { can } = useAuth()
  const qc = useQueryClient()
  const toast = useToast()
  const [kind, setKind] = useState<'dataset' | 'model' | 'rag'>('dataset')
  const [datasetId, setDatasetId] = useState('')
  const [modelId, setModelId] = useState('')
  const [question, setQuestion] = useState('')
  const [error, setError] = useState<string | null>(null)
  const datasets = useQuery({ queryKey: ['datasets'], queryFn: () => api<Dataset[]>('/datasets'), enabled: can('write') })
  const models = useQuery({ queryKey: ['models'], queryFn: () => api<Model[]>('/ml/models'), enabled: can('write') })
  const gen = useMutation({
    mutationFn: (body: Record<string, unknown>) => api<{ report_id: number; title: string }>('/reports', { body }),
    onSuccess: (r) => { qc.invalidateQueries({ queryKey: ['reports'] }); toast({ tone: 'success', title: 'Report generated', body: r.title }); onCreated(r.report_id) },
    onError: (e) => setError(errorMessage(e)),
  })
  if (!can('write')) return null
  const submit = () => {
    setError(null)
    if (kind === 'dataset' && !datasetId) return setError('Choose a dataset')
    if (kind === 'model' && !modelId) return setError('Choose a model')
    if (kind === 'rag' && question.trim().length < 3) return setError('Enter a question')
    gen.mutate({ kind, dataset_id: kind === 'dataset' ? Number(datasetId) : undefined, model_id: kind === 'model' ? Number(modelId) : undefined, question: kind === 'rag' ? question.trim() : undefined })
  }
  return (
    <section aria-labelledby="gen" className="rounded-[var(--radius-lg)] border border-rule bg-sheet p-5">
      <SectionTitle id="gen">New report</SectionTitle>
      <div className="grid items-end gap-4 sm:grid-cols-[180px_1fr_auto]">
        <Field label="Type">{(p) => <Select {...p} value={kind} onChange={(e) => setKind(e.target.value as typeof kind)}><option value="dataset">Dataset analysis</option><option value="model">Model evaluation</option><option value="rag">Document answer</option></Select>}</Field>
        {kind === 'dataset' && <Field label="Dataset">{(p) => <Select {...p} value={datasetId} onChange={(e) => setDatasetId(e.target.value)}><option value="">Choose…</option>{(datasets.data ?? []).map((d) => <option key={d.id} value={d.id}>{d.name} v{d.version}</option>)}</Select>}</Field>}
        {kind === 'model' && <Field label="Model">{(p) => <Select {...p} value={modelId} onChange={(e) => setModelId(e.target.value)}><option value="">Choose…</option>{(models.data ?? []).filter((m) => m.status === 'ready').map((m) => <option key={m.id} value={m.id}>{m.name} v{m.version} ({m.algorithm})</option>)}</Select>}</Field>}
        {kind === 'rag' && <Field label="Question">{(p) => <Input {...p} value={question} maxLength={500} onChange={(e) => setQuestion(e.target.value)} placeholder="Answered from your documents with citations" />}</Field>}
        <Button variant="primary" icon={<FilePlus2 size={15} />} loading={gen.isPending} onClick={submit}>Generate</Button>
      </div>
      {error && <div className="mt-3"><Notice tone="bad">{error}</Notice></div>}
    </section>
  )
}

function ReportView({ id, onDeleted }: { id: number; onDeleted: () => void }) {
  const { can } = useAuth()
  const qc = useQueryClient()
  const toast = useToast()
  const [confirm, setConfirm] = useState(false)
  const q = useQuery({ queryKey: ['report', id], queryFn: () => api<ReportRow & { markdown: string }>(`/reports/${id}`) })
  const del = useMutation({
    mutationFn: () => api(`/reports/${id}`, { method: 'DELETE' }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['reports'] }); setConfirm(false); onDeleted(); toast({ tone: 'success', title: 'Report deleted' }) },
    onError: (e) => toast({ tone: 'error', title: 'Delete failed', body: errorMessage(e) }),
  })
  if (q.isLoading) return <LoadingBlock rows={10} />
  if (q.error) return <ErrorState error={q.error} />
  const r = q.data!
  const dl = (fmt: 'pdf' | 'md') => download(`/reports/${id}/download?format=${fmt}`, `report-${id}.${fmt}`).catch((e) => toast({ tone: 'error', title: 'Download failed', body: errorMessage(e) }))
  return (
    <article className="min-w-0">
      <div className="mb-4 flex flex-wrap items-center justify-end gap-2">
        <Button size="sm" icon={<FileDown size={14} />} onClick={() => dl('pdf')}>Download PDF</Button>
        <Button size="sm" icon={<FileDown size={14} />} onClick={() => dl('md')}>Markdown</Button>
        {can('write') && <IconButton label="Delete report" onClick={() => setConfirm(true)}><Trash2 size={14} /></IconButton>}
      </div>
      <div className="report rounded-[var(--radius-lg)] border border-rule bg-sheet px-6 py-8 md:px-10">
        <Markdown remarkPlugins={[remarkGfm]} urlTransform={urlTransform}>{r.markdown}</Markdown>
      </div>
      <ConfirmDialog open={confirm} onClose={() => setConfirm(false)} onConfirm={() => del.mutate()} loading={del.isPending} danger title="Delete this report?" confirmLabel="Delete report">
        The Markdown and PDF files are removed. The data it was built from is not affected.
      </ConfirmDialog>
    </article>
  )
}
