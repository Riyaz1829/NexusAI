import { Bar, BarChart, CartesianGrid, Cell, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { num } from '../../lib/format'
import { AXIS, GRID, INK, INK_3, SERIES } from './scales'

const tick = { fill: INK_3, fontSize: 11, fontFamily: 'IBM Plex Sans, sans-serif' }

function Tip({ active, payload, label, unit }: { active?: boolean; payload?: { value: number; payload: Record<string, unknown> }[]; label?: string; unit?: string }) {
  if (!active || !payload?.length) return null
  const p = payload[0]
  return (
    <div className="rounded-[4px] border border-rule bg-sheet px-2.5 py-1.5 text-[12px] shadow-[0_6px_16px_-8px_rgba(21,25,31,0.35)]">
      <div className="text-ink-3">{(p.payload.tip as string) ?? label}</div>
      <div className="tnum font-medium" style={{ color: INK }}>{num(p.value)}{unit ? ` ${unit}` : ''}</div>
    </div>
  )
}

/** Vertical bars (histogram / time series). One series, so no legend; bars max 24px, 4px rounded data-end. */
export function ColumnChart({ data, x, y, unit, color = SERIES[0], highlight }: {
  data: Record<string, unknown>[]
  x: string
  y: string
  unit?: string
  color?: string
  highlight?: (d: Record<string, unknown>) => boolean
}) {
  return (
    <ResponsiveContainer width="100%" height="100%">
      <BarChart data={data} margin={{ top: 8, right: 4, bottom: 0, left: -12 }} barCategoryGap={2}>
        <CartesianGrid vertical={false} stroke={GRID} />
        <XAxis dataKey={x} tick={tick} tickLine={false} axisLine={{ stroke: AXIS }} interval="preserveStartEnd" minTickGap={18} />
        <YAxis tick={tick} tickLine={false} axisLine={false} allowDecimals={false} tickFormatter={(v) => num(v, 1)} width={48} />
        <Tooltip content={<Tip unit={unit} />} cursor={{ fill: 'rgba(21,25,31,0.04)' }} />
        <Bar dataKey={y} maxBarSize={24} radius={[4, 4, 0, 0]} isAnimationActive={false}>
          {data.map((d, i) => <Cell key={i} fill={highlight && !highlight(d) ? '#b6d5f8' : color} />)}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  )
}

/** Horizontal bars for ranked categories (value counts, feature importance, model comparison). */
export function RankBars({ data, label, value, unit, format = (v: number) => num(v, 3), color = SERIES[0] }: {
  data: Record<string, unknown>[]
  label: string
  value: string
  unit?: string
  format?: (v: number) => string
  color?: string
}) {
  const max = Math.max(...data.map((d) => Math.abs(Number(d[value]) || 0)), 0)
  return (
    <ul className="space-y-1.5" role="list">
      {data.map((d, i) => {
        const v = Number(d[value]) || 0
        return (
          <li key={i} className="group grid grid-cols-[minmax(90px,38%)_1fr_auto] items-center gap-3 text-[12.5px]" title={`${d[label]}: ${format(v)}${unit ? ' ' + unit : ''}`}>
            <span className="truncate text-ink-2">{String(d[label])}</span>
            <span className="relative h-[14px]">
              <span className="absolute inset-y-0 left-0 rounded-r-[4px] transition-[filter] duration-150 group-hover:brightness-90"
                style={{ width: `${max ? (Math.abs(v) / max) * 100 : 0}%`, background: color, minWidth: v ? 2 : 0 }} />
            </span>
            <span className="tnum w-16 text-right text-ink">{format(v)}</span>
          </li>
        )
      })}
    </ul>
  )
}

/** Line chart for change over time; 2px lines, legend for >= 2 series, crosshair tooltip. One y-axis only. */
export function LineSeries({ data, x, series }: { data: Record<string, unknown>[]; x: string; series: { key: string; label: string }[] }) {
  return (
    <div className="flex h-full flex-col">
      {series.length > 1 && (
        <ul className="mb-1 flex gap-4 text-[11.5px] text-ink-2" aria-label="Legend">
          {series.map((s, i) => <li key={s.key} className="inline-flex items-center gap-1.5"><span className="h-[2px] w-4 rounded" style={{ background: SERIES[i] }} aria-hidden />{s.label}</li>)}
        </ul>
      )}
      <div className="min-h-0 flex-1">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 6, right: 8, bottom: 0, left: -12 }}>
            <CartesianGrid vertical={false} stroke={GRID} />
            <XAxis dataKey={x} tick={tick} tickLine={false} axisLine={{ stroke: AXIS }} minTickGap={16} />
            <YAxis tick={tick} tickLine={false} axisLine={false} width={52} tickFormatter={(v) => num(v, 3)} domain={['auto', 'auto']} />
            <Tooltip cursor={{ stroke: AXIS }} contentStyle={{ border: '1px solid #dcd7cc', borderRadius: 4, fontSize: 12, fontFamily: 'IBM Plex Sans' }} formatter={(v) => num(Number(v), 4)} />
            {series.map((s, i) => <Line key={s.key} type="monotone" dataKey={s.key} name={s.label} stroke={SERIES[i]} strokeWidth={2} dot={false} activeDot={{ r: 4, stroke: '#fff', strokeWidth: 2 }} isAnimationActive={false} />)}
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  )
}
