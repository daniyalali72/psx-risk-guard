import { useCallback, useEffect, useState } from 'react'
import { api, num, type HistoryItem, type VerifyResult } from '../api'
import { DecisionBadge, Empty, ErrorBox, Loading, Section } from '../components'

function DetailPanel({ item }: { item: HistoryItem }) {
  const [verify, setVerify] = useState<VerifyResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)

  const runVerify = async () => {
    setBusy(true)
    setError(null)
    try {
      setVerify(await api.verify(item.decision_id))
    } catch (e) {
      setError(e)
    } finally {
      setBusy(false)
    }
  }

  const rows: [string, string][] = [
    ['Decision ID', String(item.decision_id)],
    ['Trade ID', String(item.trade_id)],
    ['Portfolio ID', String(item.portfolio_id)],
    ['Trade', `${item.side} ${num(item.quantity, 6)} ${item.symbol}`],
    ['Decision', item.decision],
    ['Policy version', item.policy_version === null ? '—' : `v${item.policy_version}`],
    ['Data version (last price date)', item.data_version],
    ['Model version', item.model_version],
    ['Stored at', new Date(item.created_at).toLocaleString()],
  ]

  return (
    <div className="rounded-lg border border-neutral-800 bg-neutral-900 p-4">
      <h3 className="text-sm font-semibold text-neutral-100">Decision #{item.decision_id} detail</h3>
      <dl className="mt-3 grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2">
        {rows.map(([k, v]) => (
          <div key={k} className="flex justify-between gap-4 border-b border-neutral-800 pb-1">
            <dt className="text-neutral-400">{k}</dt>
            <dd className="text-right text-neutral-100">{v}</dd>
          </div>
        ))}
      </dl>
      <p className="mt-3 text-sm text-neutral-200">
        <span className="text-neutral-400">Explanation stored with the decision: </span>
        {item.explanation}
      </p>
      <p className="mt-2 text-xs text-neutral-500">
        The history endpoint returns the fields above. The full stored snapshot, policy JSON and
        per-rule results are not exposed by a detail endpoint in this API; Verify re-runs the stored
        decision from its stored inputs and compares the recomputed decision and rule results with
        the stored record.
      </p>
      <div className="mt-3 flex items-center gap-3">
        <button
          onClick={runVerify}
          disabled={busy}
          className="rounded bg-sky-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-sky-500 disabled:opacity-50"
        >
          {busy ? 'Verifying…' : 'Verify this decision'}
        </button>
        {verify && (
          <span
            className={`text-sm font-semibold ${verify.status === 'match' ? 'text-emerald-300' : 'text-red-300'}`}
          >
            {verify.status === 'match' ? '✓ Match' : '✗ Mismatch'} — {verify.reason} (stored:{' '}
            {verify.stored_decision}, recomputed: {verify.recomputed_decision})
          </span>
        )}
      </div>
      {error !== null && (
        <div className="mt-3">
          <ErrorBox error={error} />
        </div>
      )}
    </div>
  )
}

export default function DecisionHistory() {
  const [items, setItems] = useState<HistoryItem[] | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [selected, setSelected] = useState<number | null>(null)

  const load = useCallback(() => {
    setError(null)
    api
      .history(100)
      .then(setItems)
      .catch(setError)
  }, [])

  useEffect(load, [load])

  if (error) return <ErrorBox error={error} onRetry={load} />
  if (!items) return <Loading label="Loading decision history…" />

  const selectedItem = items.find((i) => i.decision_id === selected) ?? null

  return (
    <div>
      <Section title={`Decisions (${items.length})`}>
        {items.length === 0 ? (
          <Empty>
            No decisions yet. Evaluate a trade in the Trade Simulator and it will be stored here.
          </Empty>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-neutral-800">
            <table className="w-full text-left text-sm">
              <thead className="bg-neutral-800/60 text-xs uppercase text-neutral-400">
                <tr>
                  <th className="px-3 py-2">#</th>
                  <th className="px-3 py-2">When</th>
                  <th className="px-3 py-2">Trade</th>
                  <th className="px-3 py-2">Decision</th>
                  <th className="px-3 py-2">Policy</th>
                  <th className="px-3 py-2">Data version</th>
                  <th className="px-3 py-2"></th>
                </tr>
              </thead>
              <tbody>
                {items.map((h) => (
                  <tr
                    key={h.decision_id}
                    className={`border-t border-neutral-800 ${selected === h.decision_id ? 'bg-neutral-800/40' : ''}`}
                  >
                    <td className="px-3 py-2 text-neutral-300">{h.decision_id}</td>
                    <td className="px-3 py-2 text-neutral-300">{new Date(h.created_at).toLocaleString()}</td>
                    <td className="px-3 py-2 text-neutral-200">
                      {h.side} {num(h.quantity, 4)} {h.symbol}
                    </td>
                    <td className="px-3 py-2">
                      <DecisionBadge decision={h.decision} />
                    </td>
                    <td className="px-3 py-2 text-neutral-300">v{h.policy_version ?? '—'}</td>
                    <td className="px-3 py-2 text-neutral-300">{h.data_version}</td>
                    <td className="px-3 py-2">
                      <button
                        onClick={() => setSelected(selected === h.decision_id ? null : h.decision_id)}
                        className="rounded bg-neutral-700 px-3 py-1 text-xs font-medium text-white hover:bg-neutral-600"
                      >
                        {selected === h.decision_id ? 'Close' : 'Detail'}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Section>
      {selectedItem && (
        <Section title="Detail">
          <DetailPanel item={selectedItem} />
        </Section>
      )}
    </div>
  )
}
