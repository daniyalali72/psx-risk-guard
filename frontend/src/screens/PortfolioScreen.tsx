import { useCallback, useEffect, useState } from 'react'
import { api, num, pct, pkr, type Policies, type Portfolio } from '../api'
import { Empty, ErrorBox, FractionBars, Loading, Section, Stat } from '../components'

function HoldingRow({
  holding,
  onSaved,
}: {
  holding: Portfolio['holdings'][number]
  onSaved: (p: Portfolio) => void
}) {
  const [qty, setQty] = useState(String(holding.quantity))
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<unknown>(null)
  const [note, setNote] = useState<string | null>(null)

  useEffect(() => setQty(String(holding.quantity)), [holding.quantity])

  const save = async () => {
    const value = Number(qty)
    if (Number.isNaN(value) || value < 0) {
      setErr(new Error('Quantity must be a number at or above 0. Set 0 to remove the holding.'))
      return
    }
    setBusy(true)
    setErr(null)
    setNote(null)
    try {
      const updated = await api.editHolding(holding.symbol, value)
      onSaved(updated)
      setNote('Saved.')
    } catch (e) {
      setErr(e)
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <tr className="border-t border-neutral-800">
        <td className="px-3 py-2 font-medium text-neutral-100">{holding.symbol}</td>
        <td className="px-3 py-2 text-neutral-300">{holding.sector}</td>
        <td className="px-3 py-2">
          <input
            type="number"
            step="any"
            min="0"
            value={qty}
            onChange={(e) => setQty(e.target.value)}
            className="w-32 rounded border border-neutral-700 bg-neutral-800 px-2 py-1 text-neutral-50"
            aria-label={`Quantity for ${holding.symbol}`}
          />
        </td>
        <td className="px-3 py-2 text-neutral-300">{num(holding.avg_cost)}</td>
        <td className="px-3 py-2 text-neutral-300">{num(holding.last_close)}</td>
        <td className="px-3 py-2 text-neutral-300">{pkr(holding.value)}</td>
        <td className="px-3 py-2 text-neutral-200">{pct(holding.weight)}</td>
        <td className="px-3 py-2">
          <button
            onClick={save}
            disabled={busy}
            className="rounded bg-sky-600 px-3 py-1 text-xs font-medium text-white hover:bg-sky-500 disabled:opacity-50"
          >
            {busy ? 'Saving…' : 'Save'}
          </button>
          {note && <span className="ml-2 text-xs text-emerald-300">{note}</span>}
        </td>
      </tr>
      {err !== null && (
        <tr className="border-t border-neutral-800">
          <td colSpan={8} className="px-3 py-2">
            <ErrorBox error={err} />
          </td>
        </tr>
      )}
    </>
  )
}

export default function PortfolioScreen() {
  const [portfolio, setPortfolio] = useState<Portfolio | null>(null)
  const [policies, setPolicies] = useState<Policies | null>(null)
  const [error, setError] = useState<unknown>(null)

  const load = useCallback(() => {
    setError(null)
    Promise.all([api.portfolio(), api.policies()])
      .then(([p, pol]) => {
        setPortfolio(p)
        setPolicies(pol)
      })
      .catch(setError)
  }, [])

  useEffect(load, [load])

  if (error) return <ErrorBox error={error} onRetry={load} />
  if (!portfolio) return <Loading label="Loading portfolio…" />

  const sectorLimit = policies?.current?.policy.max_sector_exposure

  return (
    <div>
      <div className="grid gap-4 sm:grid-cols-3">
        <Stat label="Total value" value={pkr(portfolio.total_value)} sub={portfolio.name} />
        <Stat label="Cash" value={pkr(portfolio.cash)} sub={`${pct(portfolio.cash_fraction)} of total value`} />
        <Stat label="Holdings" value={String(portfolio.holdings.length)} sub="Priced at the latest stored close, not live quotes" />
      </div>

      <Section title="Holdings">
        {portfolio.holdings.length === 0 ? (
          <Empty>This portfolio has no holdings yet.</Empty>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-neutral-800">
            <table className="w-full text-left text-sm">
              <thead className="bg-neutral-800/60 text-xs uppercase text-neutral-400">
                <tr>
                  <th className="px-3 py-2">Symbol</th>
                  <th className="px-3 py-2">Sector</th>
                  <th className="px-3 py-2">Quantity (edit)</th>
                  <th className="px-3 py-2">Avg cost</th>
                  <th className="px-3 py-2">Last close</th>
                  <th className="px-3 py-2">Value</th>
                  <th className="px-3 py-2">Weight</th>
                  <th className="px-3 py-2"></th>
                </tr>
              </thead>
              <tbody>
                {portfolio.holdings.map((h) => (
                  <HoldingRow key={h.symbol} holding={h} onSaved={setPortfolio} />
                ))}
              </tbody>
            </table>
          </div>
        )}
        <p className="mt-2 text-xs text-neutral-500">
          Editing a quantity here is a portfolio edit, not a trade: it does not move cash, does not
          run the policy engine and writes no decision record. Use the Trade Simulator for
          policy-checked trades. Setting a quantity to 0 removes the holding.
        </p>
      </Section>

      <Section title="Sector concentration">
        <div className="rounded-lg border border-neutral-800 bg-neutral-900 p-4">
          <FractionBars
            data={Object.entries(portfolio.sector_allocation).map(([label, fraction]) => ({ label, fraction }))}
            limit={sectorLimit}
            limitLabel={sectorLimit !== undefined ? `max sector exposure limit ${pct(sectorLimit)}` : undefined}
          />
        </div>
      </Section>

      <Section title="Stock weights">
        <div className="rounded-lg border border-neutral-800 bg-neutral-900 p-4">
          <FractionBars
            data={portfolio.holdings.map((h) => ({ label: h.symbol, fraction: h.weight }))}
            limit={policies?.current?.policy.max_stock_exposure}
            limitLabel={
              policies?.current
                ? `max single-stock exposure limit ${pct(policies.current.policy.max_stock_exposure)}`
                : undefined
            }
          />
          <p className="mt-2 text-xs text-neutral-500">Cash: {pct(portfolio.cash_fraction)} of total value.</p>
        </div>
      </Section>
    </div>
  )
}
