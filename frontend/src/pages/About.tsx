import { ownerProfile as me } from '../config/profile'
import { LogoMark } from '../components/Logo'

const STACK: [string, string][] = [
  ['Interface', 'React 19, TypeScript, Vite, Tailwind CSS, TanStack Query, Recharts'],
  ['API', 'FastAPI, Pydantic, SQLAlchemy 2, Alembic; PostgreSQL in Docker, SQLite for local development'],
  ['Data', 'pandas and NumPy profiling, versioned cleaning operations'],
  ['Retrieval', 'Sentence-Transformers (all-MiniLM-L6-v2) embeddings, ChromaDB, LangChain text splitters'],
  ['Language models', 'Provider abstraction over Ollama (local) or Anthropic, with a deterministic no-LLM mode'],
  ['Machine learning', 'scikit-learn Pipelines with ColumnTransformer, PyTorch MLP with early stopping; a separate TensorFlow/Keras demo'],
  ['Agents', 'Supervisor and specialist agents over a typed, permission-checked tool registry with human approval'],
  ['Protocols', 'Model Context Protocol server (official Python SDK) and an Agent2Agent server and client (a2a-sdk)'],
]

const PRINCIPLES: [string, string][] = [
  ['Computed, then narrated', 'Statistics, metrics and charts are computed by code. Language models only phrase them, and any number a model writes that is not in the computed facts is flagged.'],
  ['Cited or declined', 'Document answers carry document and page citations that are checked against the retrieved passages. If nothing relevant is retrieved, the answer says the information was not found.'],
  ['Asked before acting', 'Agents use a fixed set of typed tools — no arbitrary code, SQL, shell or file access. Training models and changing datasets wait for a human approval.'],
  ['Owned and audited', 'Every resource belongs to a workspace; API keys are scoped, expiring and revocable; consequential actions are written to an audit log with request IDs.'],
]

function Missing({ what }: { what: string }) {
  return <span className="text-ink-3">{what} not provided yet</span>
}

export default function AboutPage() {
  const hasProfile = me.name || me.bio.length || me.role
  return (
    <div className="animate-fade-up">
      <header className="border-b border-rule pb-6">
        <div className="eyebrow mb-2">About Us</div>
        <h1 className="display text-[40px] leading-[1.08] text-ink">The people and the project</h1>
        <nav aria-label="About sections" className="mt-5 flex gap-6 text-[14px]">
          <a href="#about-me" className="link">About Me</a>
          <a href="#about-project" className="link">About Our Project</a>
        </nav>
      </header>

      <section id="about-me" aria-labelledby="about-me-title" className="grid scroll-mt-24 gap-8 border-b border-rule py-12 lg:grid-cols-[260px_1fr]">
        <div>
          <div className="eyebrow">01</div>
          <h2 id="about-me-title" className="display mt-1 text-[28px] text-ink">About Me</h2>
        </div>
        <div className="max-w-2xl space-y-5">
          <div>
            <div className="display text-[24px] text-ink">{me.name ?? <Missing what="Name" />}</div>
            <div className="text-[14px] text-ink-2">{[me.role, me.location].filter(Boolean).join(' · ') || <Missing what="Role and location" />}</div>
          </div>
          {me.bio.length ? me.bio.map((p, i) => <p key={i} className="text-[15px] leading-relaxed text-ink">{p}</p>) : (
            <p className="text-[14px] leading-relaxed text-ink-2">
              This section is reserved for the project owner. It is intentionally left blank instead of filled with
              invented details.{' '}
              <span className="text-ink-3">To publish it, edit <code className="font-mono text-[12px]">frontend/src/config/profile.ts</code> with verified information only.</span>
            </p>
          )}
          {me.focus.length > 0 && <ul className="flex flex-wrap gap-2">{me.focus.map((f) => <li key={f} className="rounded-[4px] border border-rule bg-sheet px-2 py-1 text-[12.5px] text-ink-2">{f}</li>)}</ul>}
          {me.contact.length > 0 && <ul className="flex flex-wrap gap-4 text-[14px]">{me.contact.map((c) => <li key={c.href}><a href={c.href} className="link" rel="noopener noreferrer" target="_blank">{c.label}</a></li>)}</ul>}
          {!hasProfile && <p className="text-[12.5px] text-ink-3">No links, employers, qualifications or achievements are shown until the owner adds them.</p>}
        </div>
      </section>

      <section id="about-project" aria-labelledby="about-project-title" className="grid scroll-mt-24 gap-8 py-12 lg:grid-cols-[260px_1fr]">
        <div>
          <div className="eyebrow">02</div>
          <h2 id="about-project-title" className="display mt-1 text-[28px] text-ink">About Our Project</h2>
          <div className="mt-4"><LogoMark size={40} /></div>
        </div>
        <div className="max-w-3xl space-y-10">
          <p className="display text-[22px] leading-snug text-ink">
            NexusAI is a self-hostable business-intelligence workspace that joins data analysis, document research,
            machine learning and AI agents — and keeps every answer traceable to the data or page it came from.
          </p>
          <div>
            <h3 className="eyebrow mb-3">Principles</h3>
            <dl className="grid gap-x-8 gap-y-5 sm:grid-cols-2">
              {PRINCIPLES.map(([k, v]) => <div key={k} className="border-l-2 border-petrol pl-4"><dt className="text-[14px] font-medium text-ink">{k}</dt><dd className="mt-1 text-[13.5px] leading-relaxed text-ink-2">{v}</dd></div>)}
            </dl>
          </div>
          <div>
            <h3 className="eyebrow mb-3">Built with</h3>
            <table className="ledger w-full text-[13.5px]">
              <tbody>{STACK.map(([k, v]) => <tr key={k}><th scope="row" className="w-44 !border-b !border-rule !text-[13px] !font-medium !text-ink">{k}</th><td className="text-ink-2">{v}</td></tr>)}</tbody>
            </table>
          </div>
          <div>
            <h3 className="eyebrow mb-3">Sample data</h3>
            <p className="text-[13.5px] leading-relaxed text-ink-2">
              Demonstrations use public datasets — UCI Bank Marketing, California Housing (via scikit-learn) and an RFM
              aggregation of UCI Online Retail II — and a set of synthetic documents about a fictional company,
              “Larkspur Home Goods Ltd”. No real company’s documents are included.
            </p>
          </div>
          <div>
            <h3 className="eyebrow mb-3">Known limitations</h3>
            <ul className="list-disc space-y-1 pl-5 text-[13.5px] text-ink-2">
              <li>The default local model (Llama 3.2, 3B) is small: narration quality is modest and it often omits citation markers, in which case sources are attributed by the backend and labelled as such.</li>
              <li>Scanned PDFs without a text layer are not OCR’d.</li>
              <li>Training runs in a background thread of the API process; there is no separate job queue.</li>
            </ul>
          </div>
        </div>
      </section>
    </div>
  )
}
