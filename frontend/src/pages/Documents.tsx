import { useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { BookOpenText, ExternalLink, FileText, MessageSquarePlus, RefreshCw, Search, Send, Trash2 } from 'lucide-react'
import { api, errorMessage, objectUrl } from '../lib/api'
import { useAuth } from '../lib/auth'
import { useLimits } from '../lib/hooks'
import { ago, bytes, date, num } from '../lib/format'
import type { DocumentRow } from '../lib/types'
import { PageHeader, SectionTitle } from '../components/ui/Page'
import { Button, IconButton } from '../components/ui/Button'
import { DropZone } from '../components/ui/DropZone'
import { ConfirmDialog, Dialog } from '../components/ui/Dialog'
import { EmptyState, ErrorState, LoadingBlock, Notice, Spinner, Status, Tag } from '../components/ui/Feedback'
import { Textarea } from '../components/ui/Field'
import { Tabs } from '../components/ui/Tabs'
import { useToast } from '../components/ui/Toast'

interface Citation { block: number; document_id: number; filename: string; page_number: number | null; chunk_id: number; chunk_index: number; similarity: number; quote: string }
interface Evidence { block: number; document_id: number; filename: string; page_number: number | null; chunk_id: number; distance: number; similarity: number; text: string }
interface Answer {
  session_id: number; question: string; status: 'answered' | 'not_found'; answer: string; citations: Citation[]; evidence: Evidence[]
  mode: string; provider: string | null; confidence: string; verification?: 'verified' | 'partial' | 'attributed'; warnings: string[]
  threshold: { value: number; calibrated: boolean }; best_distance: number | null; reason?: string
}
interface Msg { id: number; role: 'user' | 'assistant'; content: string; citations: Citation[] | null; meta: Partial<Answer> | null; created_at: string }
interface Session { id: number; title: string; document_ids: number[] | null; created_at: string }

const BUSY = new Set(['uploaded', 'extracting', 'embedding', 'reindexing', 'deleting'])
const MIME: Record<string, string> = { pdf: 'PDF', txt: 'Text', md: 'Markdown', docx: 'Word' }

export default function DocumentsPage() {
  const [tab, setTab] = useState<'research' | 'library'>('research')
  const docs = useQuery({
    queryKey: ['documents'], queryFn: () => api<DocumentRow[]>('/documents'),
    refetchInterval: (q) => ((q.state.data ?? []).some((d) => BUSY.has(d.status)) ? 1500 : false),
  })
  const indexed = (docs.data ?? []).filter((d) => d.status === 'indexed')
  return (
    <div className="space-y-8 animate-fade-up">
      <PageHeader eyebrow="Documents" title="Document research"
        lede="Ask questions across your PDFs, Word, Markdown and text files. Answers cite the exact document and page; citations are checked against the retrieved passages before you see them, and the system says so when the answer is not in your documents." />
      <Tabs label="Documents sections" value={tab} onChange={setTab}
        tabs={[{ id: 'research', label: 'Research' }, { id: 'library', label: 'Library', count: docs.data?.length }]} />
      {docs.error ? <ErrorState error={docs.error} retry={() => docs.refetch()} /> : tab === 'research'
        ? <Research docs={indexed} loading={docs.isLoading} toLibrary={() => setTab('library')} />
        : <Library docs={docs.data ?? []} loading={docs.isLoading} />}
    </div>
  )
}

/* ------------------------------------------------------------------ research */

function Research({ docs, loading, toLibrary }: { docs: DocumentRow[]; loading: boolean; toLibrary: () => void }) {
  const { can } = useAuth()
  const qc = useQueryClient()
  const toast = useToast()
  const [session, setSession] = useState<number | null>(null)
  const [scope, setScope] = useState<number[]>([])
  const [question, setQuestion] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [viewer, setViewer] = useState<{ documentId: number; page: number | null; quote?: string } | null>(null)
  const sessions = useQuery({ queryKey: ['chat-sessions'], queryFn: () => api<Session[]>('/chat/sessions') })
  const messages = useQuery({ queryKey: ['chat', session], queryFn: () => api<Msg[]>(`/chat/sessions/${session}/messages`), enabled: !!session })
  const end = useRef<HTMLDivElement>(null)
  const ask = useMutation({
    mutationFn: (q: string) => api<Answer>('/rag/ask', { body: { question: q, session_id: session, document_ids: scope.length ? scope : null } }),
    onSuccess: (a) => {
      setSession(a.session_id)
      setQuestion('')
      qc.invalidateQueries({ queryKey: ['chat', a.session_id] })
      qc.invalidateQueries({ queryKey: ['chat-sessions'] })
      const first = a.citations[0]
      if (first) setViewer({ documentId: first.document_id, page: first.page_number, quote: first.quote })
    },
    onError: (e) => setError(errorMessage(e)),
  })
  const del = useMutation({
    mutationFn: (id: number) => api(`/chat/sessions/${id}`, { method: 'DELETE' }),
    onSuccess: () => { setSession(null); qc.invalidateQueries({ queryKey: ['chat-sessions'] }); toast({ tone: 'success', title: 'Conversation deleted' }) },
  })
  useEffect(() => { void end.current?.scrollIntoView?.({ behavior: 'smooth', block: 'end' }) }, [messages.data?.length, ask.isPending])
  const submit = (e: FormEvent) => {
    e.preventDefault()
    const q = question.trim()
    if (q.length < 3) return setError('Ask a question of at least 3 characters')
    if (q.length > 500) return setError('Keep the question under 500 characters')
    setError(null)
    ask.mutate(q)
  }
  if (loading) return <LoadingBlock rows={6} />
  if (docs.length === 0) return (
    <EmptyState title="No indexed documents yet" icon={<BookOpenText size={22} />} action={<Button onClick={toLibrary}>Go to the library</Button>}>
      Upload PDF, DOCX, Markdown or text files. Once indexed, you can ask questions and every answer will point to its source page.
    </EmptyState>
  )
  const msgs = messages.data ?? []
  const pending = ask.isPending ? ask.variables : null
  return (
    <div className="grid gap-8 xl:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)]">
      <div className="min-w-0 space-y-5">
        <div className="flex flex-wrap items-center gap-2">
          <label className="sr-only" htmlFor="session">Conversation</label>
          <select id="session" value={session ?? ''} onChange={(e) => setSession(e.target.value ? Number(e.target.value) : null)}
            className="h-8 max-w-[60%] truncate rounded-[var(--radius-md)] border border-rule-strong bg-sheet px-2 text-[13px] text-ink-2">
            <option value="">New conversation</option>
            {(sessions.data ?? []).map((s) => <option key={s.id} value={s.id}>{s.title} · {ago(s.created_at)}</option>)}
          </select>
          {session && <>
            <Button size="sm" variant="ghost" icon={<MessageSquarePlus size={14} />} onClick={() => setSession(null)}>New</Button>
            <IconButton label="Delete conversation" onClick={() => del.mutate(session)}><Trash2 size={14} /></IconButton>
          </>}
        </div>
        <fieldset>
          <legend className="mb-1.5 text-[12px] text-ink-3">Search in {scope.length ? `${scope.length} selected document${scope.length > 1 ? 's' : ''}` : `all ${docs.length} indexed documents`}</legend>
          <div className="flex flex-wrap gap-1.5">
            {docs.map((d) => {
              const on = scope.includes(d.id)
              return (
                <button key={d.id} type="button" aria-pressed={on} onClick={() => setScope(on ? scope.filter((x) => x !== d.id) : [...scope, d.id])}
                  className={`inline-flex max-w-[260px] items-center gap-1.5 rounded-[4px] border px-2 py-1 text-[12px] transition-colors duration-150 ${on ? 'border-petrol bg-petrol-wash text-petrol' : 'border-rule bg-sheet text-ink-2 hover:border-ink-3'}`}>
                  <FileText size={12} aria-hidden /><span className="truncate">{d.filename}</span>
                </button>
              )
            })}
          </div>
        </fieldset>

        <div className="space-y-6 border-t border-rule pt-6" aria-live="polite">
          {msgs.length === 0 && !pending && (
            <div className="text-[14px] text-ink-3">
              <p>Try for example:</p>
              <ul className="mt-2 space-y-1">
                {['What is the hotel limit per night in London?', 'How long do customers have to return an item?', 'What was revenue growth last year?'].map((s) => (
                  <li key={s}><button type="button" className="link text-left" onClick={() => setQuestion(s)}>{s}</button></li>
                ))}
              </ul>
            </div>
          )}
          {msgs.map((m) => m.role === 'user'
            ? <UserBubble key={m.id}>{m.content}</UserBubble>
            : <AnswerBlock key={m.id} text={m.content} citations={m.citations ?? []} meta={m.meta ?? {}} onCite={(c) => setViewer({ documentId: c.document_id, page: c.page_number, quote: c.quote })} />)}
          {pending && <><UserBubble>{pending}</UserBubble><div className="flex items-center gap-2 text-sm text-ink-3"><Spinner />Retrieving passages and verifying citations…</div></>}
          <div ref={end} />
        </div>

        {can('write') ? (
          <form onSubmit={submit} className="sticky bottom-4 rounded-[var(--radius-lg)] border border-rule-strong bg-sheet p-2 shadow-[0_10px_30px_-18px_rgba(21,25,31,0.4)]">
            <label htmlFor="q" className="sr-only">Question</label>
            <div className="flex items-end gap-2">
              <Textarea id="q" rows={2} value={question} maxLength={500} placeholder="Ask about your documents…" className="!border-0 !shadow-none resize-none"
                onChange={(e) => setQuestion(e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); submit(e) } }} />
              <Button type="submit" variant="primary" loading={ask.isPending} icon={<Send size={14} />} aria-label="Ask">Ask</Button>
            </div>
            {error && <p role="alert" className="px-2 pb-1 text-[12px] text-bad">{error}</p>}
          </form>
        ) : <Notice tone="info">Viewers can read past conversations; asking new questions needs Analyst access.</Notice>}
      </div>

      <aside className="min-w-0 xl:sticky xl:top-20 xl:self-start" aria-label="Source viewer">
        {viewer ? <SourceViewer {...viewer} docs={docs} onClose={() => setViewer(null)} /> : (
          <div className="rounded-[var(--radius-lg)] border border-dashed border-rule-strong px-6 py-10 text-[13.5px] text-ink-3">
            <Search size={18} className="mb-3" aria-hidden />
            Select a citation such as <span className="font-mono text-ink-2">[1]</span> to open the source page here, with the cited passage highlighted.
          </div>
        )}
      </aside>
    </div>
  )
}

function UserBubble({ children }: { children: ReactNode }) {
  return <div className="ml-auto max-w-[85%] rounded-[var(--radius-lg)] rounded-br-[3px] bg-ink px-4 py-2.5 text-[14px] text-paper">{children}</div>
}

export function AnswerBlock({ text, citations, meta, onCite }: { text: string; citations: Citation[]; meta: Partial<Answer>; onCite: (c: Citation) => void }) {
  const byBlock = new Map(citations.map((c) => [c.block, c]))
  const parts = text.split(/(\[\d{1,2}\])/g)
  const notFound = meta.status === 'not_found'
  const verif = meta.verification
  return (
    <article className="space-y-3">
      <div className="flex flex-wrap items-center gap-2 text-[12px] text-ink-3">
        {notFound ? <Status value="not_found" label="Not found in your documents" /> : <Status value={verif === 'verified' ? 'completed' : 'partial'} label={verif === 'verified' ? 'Citations verified' : verif === 'attributed' ? 'Sources attributed by backend' : 'Partially verified'} />}
        <span>· {meta.mode === 'llm' ? meta.provider : meta.mode === 'extractive' ? 'extractive (no LLM)' : 'retrieval threshold'}</span>
        {meta.best_distance != null && <span>· best distance {num(meta.best_distance, 3)} / threshold {meta.threshold?.value}{meta.threshold && !meta.threshold.calibrated ? ' (uncalibrated)' : ''}</span>}
      </div>
      <p className={`max-w-prose text-[15px] leading-relaxed ${notFound ? 'text-ink-2' : 'text-ink'}`}>
        {parts.map((p, i) => {
          const m = /^\[(\d{1,2})\]$/.exec(p)
          const c = m ? byBlock.get(Number(m[1])) : undefined
          if (!c) return <span key={i}>{p}</span>
          return (
            <button key={i} type="button" onClick={() => onCite(c)} title={`${c.filename}${c.page_number ? `, page ${c.page_number}` : ''}`}
              className="mx-0.5 inline-flex h-5 min-w-5 items-center justify-center rounded-[4px] bg-petrol-wash px-1 align-[1px] font-mono text-[11px] text-petrol transition-colors hover:bg-petrol hover:text-white">
              {c.block}
            </button>
          )
        })}
      </p>
      {notFound && meta.reason && <p className="text-[12.5px] text-ink-3">Reason: {meta.reason}.</p>}
      {(meta.warnings ?? []).map((w, i) => <Notice key={i} tone="warn">{w}</Notice>)}
      {citations.length > 0 && (
        <ol className="space-y-1.5 border-l-2 border-rule pl-3">
          {citations.map((c) => (
            <li key={c.block}>
              <button type="button" onClick={() => onCite(c)} className="group flex w-full items-baseline gap-2 text-left text-[12.5px]">
                <span className="font-mono text-petrol">[{c.block}]</span>
                <span className="text-ink-2 group-hover:text-ink">{c.filename}{c.page_number ? `, p. ${c.page_number}` : ''}</span>
                <span className="ml-auto shrink-0 font-mono text-[11px] text-ink-3">sim {c.similarity.toFixed(2)}</span>
              </button>
            </li>
          ))}
        </ol>
      )}
    </article>
  )
}

function highlight(text: string, quote?: string): ReactNode {
  if (!quote) return text
  const needle = quote.slice(0, 120).trim()
  const i = text.indexOf(needle)
  if (i < 0) return text
  const endI = text.indexOf(quote.trim()) === i ? i + quote.trim().length : i + needle.length
  return <>{text.slice(0, i)}<mark className="rounded-[2px] bg-[#fff1c2] px-0.5 text-ink">{text.slice(i, endI)}</mark>{text.slice(endI)}</>
}

function SourceViewer({ documentId, page, quote, docs, onClose }: { documentId: number; page: number | null; quote?: string; docs: DocumentRow[]; onClose: () => void }) {
  const doc = docs.find((d) => d.id === documentId)
  const [pg, setPg] = useState(page)
  const [pdfOpen, setPdfOpen] = useState(false)
  useEffect(() => { setPg(page) }, [page, documentId])
  const q = useQuery({ queryKey: ['pages', documentId, pg], queryFn: () => api<{ filename: string; page_count: number | null; chunks: { chunk_id: number; page_number: number | null; text: string }[] }>(`/documents/${documentId}/pages${pg ? `?page=${pg}` : ''}`) })
  const text = useMemo(() => (q.data?.chunks ?? []).map((c) => c.text).join('\n\n'), [q.data])
  return (
    <div className="rounded-[var(--radius-lg)] border border-rule bg-sheet">
      <div className="flex items-start justify-between gap-3 border-b border-rule px-4 py-3">
        <div className="min-w-0">
          <div className="eyebrow">Source</div>
          <div className="truncate text-[14px] font-medium text-ink">{doc?.filename ?? q.data?.filename}</div>
          <div className="text-[12px] text-ink-3">{pg ? `Page ${pg}${q.data?.page_count ? ` of ${q.data.page_count}` : ''}` : 'Whole document'}</div>
        </div>
        <div className="flex shrink-0 items-center gap-1">
          {q.data?.page_count && pg && <>
            <Button size="sm" variant="ghost" disabled={pg <= 1} onClick={() => setPg(pg - 1)} aria-label="Previous page">‹</Button>
            <Button size="sm" variant="ghost" disabled={pg >= (q.data.page_count ?? 1)} onClick={() => setPg(pg + 1)} aria-label="Next page">›</Button>
          </>}
          {doc?.file_type === 'pdf' && <Button size="sm" variant="ghost" icon={<ExternalLink size={13} />} onClick={() => setPdfOpen(true)}>Original</Button>}
          <IconButton label="Close source" onClick={onClose}>×</IconButton>
        </div>
      </div>
      <div className="max-h-[62vh] overflow-auto px-5 py-4">
        {q.isLoading ? <LoadingBlock rows={8} /> : q.error ? <ErrorState error={q.error} /> : (
          <pre className="whitespace-pre-wrap font-serif text-[15px] leading-[1.7] text-ink">{highlight(text, pg === page ? quote : undefined) || <span className="text-ink-3">No extracted text on this page.</span>}</pre>
        )}
      </div>
      {pdfOpen && doc && <PdfDialog doc={doc} page={pg} onClose={() => setPdfOpen(false)} />}
    </div>
  )
}

function PdfDialog({ doc, page, onClose }: { doc: DocumentRow; page: number | null; onClose: () => void }) {
  const [url, setUrl] = useState<string | null>(null)
  const [err, setErr] = useState<unknown>(null)
  useEffect(() => {
    let u: string | null = null
    objectUrl(`/documents/${doc.id}/file`).then((x) => { u = x; setUrl(x) }).catch(setErr)
    return () => { if (u) URL.revokeObjectURL(u) }
  }, [doc.id])
  return (
    <Dialog open onClose={onClose} title={`${doc.filename}${page ? ` — page ${page}` : ''}`} wide>
      {err ? <ErrorState error={err} /> : url ? <iframe title={doc.filename} src={`${url}#page=${page ?? 1}`} className="h-[65vh] w-full rounded border border-rule" /> : <LoadingBlock rows={6} />}
    </Dialog>
  )
}

/* ------------------------------------------------------------------ library */

function Library({ docs, loading }: { docs: DocumentRow[]; loading: boolean }) {
  const { can } = useAuth()
  const limits = useLimits()
  const qc = useQueryClient()
  const toast = useToast()
  const [toDelete, setToDelete] = useState<DocumentRow | null>(null)
  const refresh = () => qc.invalidateQueries({ queryKey: ['documents'] })
  const upload = useMutation({
    mutationFn: (f: File) => { const form = new FormData(); form.append('file', f); return api<DocumentRow>('/documents', { form }) },
    onSuccess: (d) => { refresh(); toast({ tone: 'info', title: 'Indexing started', body: `${d.filename} is being extracted and embedded.` }) },
    onError: (e) => toast({ tone: 'error', title: 'Upload failed', body: errorMessage(e) }),
  })
  const reindex = useMutation({
    mutationFn: (id: number) => api<DocumentRow>(`/documents/${id}/reindex`, { method: 'POST' }),
    onSuccess: () => { refresh(); toast({ tone: 'info', title: 'Re-indexing started', body: 'The current index stays searchable until the new one is ready.' }) },
    onError: (e) => toast({ tone: 'error', title: 'Re-index failed', body: errorMessage(e) }),
  })
  const del = useMutation({
    mutationFn: (id: number) => api(`/documents/${id}`, { method: 'DELETE' }),
    onSuccess: () => { refresh(); setToDelete(null); toast({ tone: 'success', title: 'Document deleted', body: 'Its vectors were removed from the index.' }) },
    onError: (e) => toast({ tone: 'error', title: 'Delete failed', body: errorMessage(e) }),
  })
  return (
    <div className="space-y-8">
      {can('write') && <DropZone accept={['.pdf', '.docx', '.md', '.txt']} maxBytes={limits.max_upload_mb * 1024 * 1024} onFile={(f) => upload.mutate(f)} disabled={upload.isPending}
        label={upload.isPending ? 'Uploading…' : 'Drop a PDF, DOCX, Markdown or text file'} hint={`Up to ${limits.max_upload_mb} MB. Text is extracted per page, chunked and embedded locally.`} />}
      <section>
        <SectionTitle aside={`${docs.filter((d) => d.status === 'indexed').length} indexed`}>Library</SectionTitle>
        {loading ? <LoadingBlock /> : docs.length === 0 ? <EmptyState title="No documents">Synthetic sample documents (a fictional company) are in <code className="font-mono text-[12px]">samples/documents</code>.</EmptyState> : (
          <div className="overflow-x-auto">
            <table className="ledger w-full text-[13.5px]">
              <thead><tr><th>Document</th><th>Status</th><th className="!text-right">Pages</th><th className="!text-right">Chunks</th><th>Index</th><th className="!text-right">Size</th><th>Updated</th><th /></tr></thead>
              <tbody>
                {docs.map((d) => (
                  <tr key={d.id}>
                    <td><div className="font-medium text-ink">{d.filename}</div><div className="text-[12px] text-ink-3">{MIME[d.file_type] ?? d.file_type}</div></td>
                    <td><Status value={d.status} />{d.error && <div className="mt-0.5 max-w-[260px] truncate text-[11.5px] text-bad" title={d.error}>{d.error}</div>}</td>
                    <td className="tnum text-right">{d.page_count ?? '—'}</td>
                    <td className="tnum text-right">{d.chunk_count}</td>
                    <td className="text-[12px] text-ink-2">{d.embedding_model ? <><Tag>v{d.index_version}</Tag> <span title={d.embedding_model}>{d.embedding_model.split('/').pop()}</span> · {d.chunk_size}/{d.chunk_overlap}</> : '—'}</td>
                    <td className="tnum text-right text-ink-2">{bytes(d.size_bytes)}</td>
                    <td className="text-ink-2" title={date(d.updated_at)}>{ago(d.updated_at)}</td>
                    <td className="whitespace-nowrap text-right">
                      {can('write') && <>
                        <IconButton label={`Re-index ${d.filename}`} disabled={BUSY.has(d.status)} onClick={() => reindex.mutate(d.id)}><RefreshCw size={14} /></IconButton>
                        <IconButton label={`Delete ${d.filename}`} disabled={d.status === 'deleting'} onClick={() => setToDelete(d)}><Trash2 size={14} /></IconButton>
                      </>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      <ConfirmDialog open={!!toDelete} onClose={() => setToDelete(null)} onConfirm={() => toDelete && del.mutate(toDelete.id)} loading={del.isPending} danger
        title={`Delete ${toDelete?.filename}?`} confirmLabel="Delete document">
        The file, its chunks and its vectors are removed. Past answers keep their citation text but the source page can no longer be opened.
      </ConfirmDialog>
    </div>
  )
}
