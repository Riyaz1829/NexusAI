import { useState, type ReactNode } from 'react'
import { BarChart3, Table2 } from 'lucide-react'

/** Every chart ships with a table view of the same data (accessibility + exact values). */
export function ChartFrame({ title, caption, children, table, height = 240, actions }: {
  title: string
  caption?: ReactNode
  children: ReactNode
  table: { columns: string[]; rows: (string | number)[][] }
  height?: number
  actions?: ReactNode
}) {
  const [view, setView] = useState<'chart' | 'table'>('chart')
  const btn = (v: 'chart' | 'table', icon: ReactNode, label: string) => (
    <button type="button" aria-pressed={view === v} onClick={() => setView(v)} aria-label={`${label} view`} title={`${label} view`}
      className={`inline-flex h-7 w-7 items-center justify-center rounded-[4px] transition-colors duration-150 ${view === v ? 'bg-wash text-ink' : 'text-ink-3 hover:text-ink'}`}>
      {icon}
    </button>
  )
  return (
    <figure className="min-w-0">
      <div className="mb-2 flex items-start justify-between gap-3">
        <figcaption>
          <div className="text-[13px] font-medium text-ink">{title}</div>
          {caption && <div className="text-[12px] text-ink-3">{caption}</div>}
        </figcaption>
        <div className="flex items-center gap-1">
          {actions}
          {btn('chart', <BarChart3 size={14} />, 'Chart')}
          {btn('table', <Table2 size={14} />, 'Table')}
        </div>
      </div>
      {view === 'chart' ? (
        <div style={{ height }} className="font-sans">{children}</div>
      ) : (
        <div style={{ maxHeight: Math.max(height, 200) }} className="overflow-auto rounded-[var(--radius-md)] border border-rule bg-sheet">
          <table className="ledger w-full text-[12.5px]">
            <thead className="sticky top-0 bg-sheet"><tr>{table.columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
            <tbody>{table.rows.map((r, i) => <tr key={i}>{r.map((v, j) => <td key={j} className="tnum">{v}</td>)}</tr>)}</tbody>
          </table>
        </div>
      )}
    </figure>
  )
}
