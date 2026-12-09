import type { ReactNode } from 'react'
import { pct, ruleLabel, type RuleResult } from './api'

export function Loading({ label = 'Loading…' }: { label?: string }) {
  return <p className="py-10 text-center text-sm text-neutral-400">{label}</p>
}

export function ErrorBox({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const message =
    error instanceof Error ? error.message : 'Something went wrong while loading data.'
  return (
    <div className="rounded-lg border border-red-800 bg-red-950/50 p-4 text-sm text-red-200">
      <p className="font-semibold">Could not load data</p>
      <p className="mt-1">{message}</p>
      {onRetry && (
        <button
          onClick={onRetry}
          className="mt-3 rounded bg-red-800 px-3 py-1.5 text-xs font-medium text-white hover:bg-red-700"
        >
          Try again
        </button>
      )}
    </div>
  )
}

export function Empty({ children }: { children: ReactNode }) {
  return (
    <div className="rounded-lg border border-neutral-800 bg-neutral-900 p-6 text-center text-sm text-neutral-400">
      {children}
    </div>
  )
}

export function Stat({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="rounded-lg border border-neutral-800 bg-neutral-900 p-4">
      <p className="text-xs uppercase tracking-wide text-neutral-400">{label}</p>
      <p className="mt-1 text-2xl font-semibold text-neutral-50">{value}</p>
      {sub && <p className="mt-1 text-xs text-neutral-400">{sub}</p>}
    </div>
  )
}

export function Section({
  title,
  children,
  action,
}: {
  title: string
  children: ReactNode
  action?: ReactNode
}) {
  return (
    <section className="mt-6">
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-base font-semibold text-neutral-100">{title}</h2>
        {action}
      </div>
      {children}
    </section>
  )
}

export function DecisionBadge({ decision }: { decision: string }) {
  const approved = decision === 'APPROVED'
  return (
    <span
      className={`inline-block rounded px-2 py-0.5 text-xs font-bold ${
        approved ? 'bg-emerald-900 text-emerald-200' : 'bg-red-900 text-red-200'
      }`}
    >
      {decision}
    </span>
  )
}

/** Per-rule results table, shared by the trade simulator. */
export function RuleTable({ rules }: { rules: RuleResult[] }) {
  if (rules.length === 0) return <Empty>No rule results were returned.</Empty>
  return (
    <div className="overflow-x-auto rounded-lg border border-neutral-800">
      <table className="w-full text-left text-sm">
        <thead className="bg-neutral-800/60 text-xs uppercase text-neutral-400">
          <tr>
            <th className="px-3 py-2">Rule</th>
            <th className="px-3 py-2">Current</th>
            <th className="px-3 py-2">Post-trade</th>
            <th className="px-3 py-2">Limit</th>
            <th className="px-3 py-2">Result</th>
          </tr>
        </thead>
        <tbody>
          {rules.map((r, i) => (
            <tr key={`${r.rule}-${r.subject ?? ''}-${i}`} className="border-t border-neutral-800">
              <td className="px-3 py-2 text-neutral-200">{ruleLabel(r)}</td>
              <td className="px-3 py-2 text-neutral-300">{pct(r.current_value)}</td>
              <td className="px-3 py-2 text-neutral-300">{pct(r.post_trade_value)}</td>
              <td className="px-3 py-2 text-neutral-300">{pct(r.limit)}</td>
              <td className="px-3 py-2">
                {r.status === 'skipped' || r.status === 'not_evaluated' ? (
                  <span className="text-xs font-medium text-neutral-400">
                    {r.status === 'skipped' ? 'Skipped (rule disabled)' : 'Not evaluated'}
                  </span>
                ) : r.passed ? (
                  <span className="text-xs font-bold text-emerald-400">PASS</span>
                ) : (
                  <span className="text-xs font-bold text-red-400">
                    FAIL{r.excess !== null && r.excess > 0 ? ` (over by ${pct(r.excess)})` : ''}
                  </span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/** Horizontal concentration bars for sector (or stock) fractions. */
export function FractionBars({
  data,
  limit,
  limitLabel,
}: {
  data: { label: string; fraction: number }[]
  limit?: number
  limitLabel?: string
}) {
  const sorted = [...data].sort((a, b) => b.fraction - a.fraction)
  if (sorted.length === 0) return <Empty>Nothing to show.</Empty>
  return (
    <div className="space-y-2">
      {sorted.map((d) => {
        const over = limit !== undefined && d.fraction > limit
        return (
          <div key={d.label} className="flex items-center gap-3 text-sm">
            <span className="w-32 shrink-0 truncate text-neutral-300">{d.label}</span>
            <div className="relative h-4 flex-1 rounded bg-neutral-800">
              <div
                className={`h-4 rounded ${over ? 'bg-red-500' : 'bg-sky-500'}`}
                style={{ width: `${Math.min(100, Math.max(0, d.fraction * 100))}%` }}
              />
              {limit !== undefined && (
                <div
                  className="absolute top-0 h-4 w-0.5 bg-amber-400"
                  style={{ left: `${Math.min(100, limit * 100)}%` }}
                  title={limitLabel}
                />
              )}
            </div>
            <span className={`w-16 shrink-0 text-right ${over ? 'text-red-300' : 'text-neutral-300'}`}>
              {pct(d.fraction)}
            </span>
          </div>
        )
      })}
      {limit !== undefined && limitLabel && (
        <p className="text-xs text-neutral-500">Amber marker: {limitLabel}</p>
      )}
    </div>
  )
}

export function warningText(w: unknown): string {
  if (typeof w === 'string') return w
  if (w && typeof w === 'object') {
    const obj = w as Record<string, unknown>
    if (typeof obj.message === 'string') return obj.message
    if (typeof obj.type === 'string') return obj.type
    return JSON.stringify(w)
  }
  return String(w)
}
