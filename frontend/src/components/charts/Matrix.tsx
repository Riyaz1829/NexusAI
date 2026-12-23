import { num } from '../../lib/format'
import { diverging, inkOn, sequential } from './scales'

/** Correlation heatmap: diverging blue<-gray->red, value printed in every cell, hover reveals the pair. */
export function CorrelationMatrix({ columns, matrix }: { columns: string[]; matrix: (number | null)[][] }) {
  return (
    <div className="overflow-auto">
      <table className="border-separate border-spacing-[2px] text-[11px]" aria-label="Correlation matrix">
        <thead>
          <tr>
            <th />
            {columns.map((c) => (
              <th key={c} scope="col" className="h-24 w-12 align-bottom font-normal text-ink-3">
                <span className="block max-w-[96px] origin-bottom-left translate-x-5 -rotate-45 truncate whitespace-nowrap text-left">{c}</span>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {matrix.map((row, i) => (
            <tr key={columns[i]}>
              <th scope="row" className="max-w-[140px] truncate pr-2 text-right font-normal text-ink-2">{columns[i]}</th>
              {row.map((v, j) => {
                const fill = v === null ? '#f4f4f4' : diverging(v)
                return (
                  <td key={j} title={`${columns[i]} × ${columns[j]}: ${v === null ? 'n/a' : v.toFixed(3)}`}
                    className="tnum h-10 w-12 rounded-[3px] text-center transition-[outline] duration-100 hover:outline hover:outline-2 hover:outline-ink"
                    style={{ background: fill, color: inkOn(fill) }}>
                    {v === null ? '–' : v.toFixed(2)}
                  </td>
                )
              })}
            </tr>
          ))}
        </tbody>
      </table>
      <div className="mt-3 flex items-center gap-2 text-[11px] text-ink-3" aria-hidden>
        <span>−1</span>
        <span className="h-2 w-40 rounded-full" style={{ background: `linear-gradient(90deg, ${diverging(-1)}, ${diverging(0)}, ${diverging(1)})` }} />
        <span>+1</span>
        <span className="ml-2">Pearson r; gray = no linear relationship</span>
      </div>
    </div>
  )
}

/** Confusion matrix: sequential single-hue, row-normalised shading, raw counts printed. */
export function ConfusionMatrix({ labels, matrix }: { labels: string[]; matrix: number[][] }) {
  return (
    <div className="overflow-auto">
      <table className="border-separate border-spacing-[2px] text-[12px]" aria-label="Confusion matrix">
        <thead>
          <tr>
            <th className="pr-2 text-right font-normal text-ink-3">actual ↓ / predicted →</th>
            {labels.map((l) => <th key={l} scope="col" className="min-w-16 px-1 pb-1 font-normal text-ink-2">{l}</th>)}
          </tr>
        </thead>
        <tbody>
          {matrix.map((row, i) => {
            const total = row.reduce((a, b) => a + b, 0) || 1
            return (
              <tr key={labels[i]}>
                <th scope="row" className="pr-2 text-right font-normal text-ink-2">{labels[i]}</th>
                {row.map((v, j) => {
                  const fill = sequential(v / total)
                  return (
                    <td key={j} title={`actual ${labels[i]}, predicted ${labels[j]}: ${v} (${((v / total) * 100).toFixed(1)}% of row)`}
                      className={`tnum h-12 min-w-16 rounded-[3px] px-2 text-center ${i === j ? 'font-semibold' : ''}`} style={{ background: fill, color: inkOn(fill) }}>
                      {num(v, 0)}
                      <span className="block text-[10px] opacity-80">{((v / total) * 100).toFixed(1)}%</span>
                    </td>
                  )
                })}
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
