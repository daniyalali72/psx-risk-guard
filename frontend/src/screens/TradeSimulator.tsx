import { useEffect, useState } from 'react'
import { api, num, pct, pkr, type EvaluateResult, type Stock } from '../api'
import { DecisionBadge, Empty, ErrorBox, FractionBars, Loading, RuleTable, Section, warningText } from '../components'

export default function TradeSimulator() {
  const [stocks, setStocks] = useState<Stock[] | null>(null)
  const [loadError, setLoadError] = useState<unknown>(null)
  const [symbol, setSymbol] = useState('')
  const [side, setSide] = useState<'BUY' | 'SELL'>('BUY')
  const [mode, setMode] = useState<'quantity' | 'value'>('value')
  const [amount, setAmount] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const [result, setResult] = useState<EvaluateResult | null>(null)

  useEffect(() => {
    api
      .stocks()
      .then((s) => {
        setStocks(s)
        if (s.length > 0) setSymbol(s[0].symbol)
      })
      .catch(setLoadError)
  }, [])

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    const value = Number(amount)
    if (!symbol || Number.isNaN(value) || value <= 0) {
      setError(new Error('Pick a stock and enter an amount above 0.'))
      return
    }
    setBusy(true)
    setError(null)
    setResult(null)
    try {
      const res = await api.evaluate(
        mode === 'quantity'
          ? { symbol, side, quantity: value }
          : { symbol, side, value },
      )
      setResult(res)
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  if (loadError) return <ErrorBox error={loadError} />
  if (!stocks) return <Loading label="Loading stocks…" />
  if (stocks.length === 0) return <Empty>No stocks are available in the data store yet.</Empty>

  const selected = stocks.find((s) => s.symbol === symbol)

  return (
    <div>
      <div className="rounded-lg border border-neutral-800 bg-neutral-900 p-4">
        <form onSubmit={submit} className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
          <label className="block text-sm">
            <span className="text-neutral-200">Stock</span>
            <select
              value={symbol}
              onChange={(e) => setSymbol(e.target.value)}
              className="mt-1 w-full rounded border border-neutral-700 bg-neutral-800 px-2 py-2 text-neutral-50"
            >
              {stocks.map((s) => (
                <option key={s.symbol} value={s.symbol}>
                  {s.symbol} — {s.sector}
                </option>
              ))}
            </select>
            {selected && (
              <span className="mt-1 block text-xs text-neutral-500">
                {selected.name} · last close {num(selected.last_close)} on {selected.last_date ?? '—'} (stored
                close, not a live quote)
              </span>
            )}
          </label>
          <label className="block text-sm">
            <span className="text-neutral-200">Side</span>
            <select
              value={side}
              onChange={(e) => setSide(e.target.value as 'BUY' | 'SELL')}
              className="mt-1 w-full rounded border border-neutral-700 bg-neutral-800 px-2 py-2 text-neutral-50"
            >
              <option value="BUY">BUY</option>
              <option value="SELL">SELL</option>
            </select>
          </label>
          <label className="block text-sm">
            <span className="text-neutral-200">Amount type</span>
            <select
              value={mode}
              onChange={(e) => setMode(e.target.value as 'quantity' | 'value')}
              className="mt-1 w-full rounded border border-neutral-700 bg-neutral-800 px-2 py-2 text-neutral-50"
            >
              <option value="value">Value (PKR)</option>
              <option value="quantity">Quantity (shares)</option>
            </select>
          </label>
          <label className="block text-sm">
            <span className="text-neutral-200">{mode === 'value' ? 'Value (PKR)' : 'Quantity (shares)'}</span>
            <input
              type="number"
              step="any"
              min="0"
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
              placeholder={mode === 'value' ? 'e.g. 150000' : 'e.g. 500'}
              className="mt-1 w-full rounded border border-neutral-700 bg-neutral-800 px-2 py-2 text-neutral-50"
            />
          </label>
          <div className="flex items-end">
            <button
              type="submit"
              disabled={busy}
              className="w-full rounded bg-sky-600 px-4 py-2 text-sm font-medium text-white hover:bg-sky-500 disabled:opacity-50"
            >
              {busy ? 'Evaluating…' : 'Evaluate trade'}
            </button>
          </div>
        </form>
        <p className="mt-3 text-xs text-neutral-500">
          How this works, honestly: this API has no separate preview endpoint, so there is no
          pre-submit preview. Submitting evaluates the trade with the policy engine and stores the
          decision; the result below shows the post-trade values the engine computed. A REJECTED
          trade changes nothing. An APPROVED trade is applied to the portfolio by the API.
        </p>
        {error !== null && (
          <div className="mt-3">
            <ErrorBox error={error} />
          </div>
        )}
      </div>

      {result && (
        <Section title="Evaluation result">
          <div
            className={`rounded-lg border p-4 ${
              result.decision === 'APPROVED'
                ? 'border-emerald-800 bg-emerald-950/40'
                : 'border-red-800 bg-red-950/40'
            }`}
          >
            <div className="flex flex-wrap items-center gap-3">
              <DecisionBadge decision={result.decision} />
              <span className="text-sm text-neutral-200">
                {result.side} {num(result.quantity, 4)} {result.symbol} at {num(result.price)} ={' '}
                {pkr(result.trade_value)}
              </span>
              <span className="text-xs text-neutral-400">
                Decision #{result.decision_id} · policy v{result.policy_version} · data version{' '}
                {result.data_version} · model {result.model_version}
              </span>
            </div>
            <p className="mt-2 text-sm text-neutral-200">{result.explanation}</p>
            {result.reasons.length > 0 && (
              <p className="mt-1 text-xs text-neutral-400">Reason codes: {result.reasons.join(', ')}</p>
            )}
          </div>

          <div className="mt-4">
            <RuleTable rules={result.rules} />
          </div>

          {result.warnings.length > 0 && (
            <div className="mt-4 rounded-lg border border-amber-800 bg-amber-950/40 p-3 text-sm text-amber-200">
              <p className="font-semibold">Soft warnings (never rejecting)</p>
              <ul className="mt-1 list-inside list-disc">
                {result.warnings.map((w, i) => (
                  <li key={i}>{warningText(w)}</li>
                ))}
              </ul>
            </div>
          )}

          <div className="mt-4 grid gap-4 lg:grid-cols-2">
            <div className="rounded-lg border border-neutral-800 bg-neutral-900 p-4">
              <h3 className="mb-2 text-sm font-semibold text-neutral-100">Post-trade stock exposures</h3>
              <FractionBars
                data={Object.entries(result.post_trade.exposures.stocks).map(([label, fraction]) => ({
                  label,
                  fraction,
                }))}
              />
            </div>
            <div className="rounded-lg border border-neutral-800 bg-neutral-900 p-4">
              <h3 className="mb-2 text-sm font-semibold text-neutral-100">Post-trade sector exposures</h3>
              <FractionBars
                data={Object.entries(result.post_trade.exposures.sectors).map(([label, fraction]) => ({
                  label,
                  fraction,
                }))}
              />
              <p className="mt-2 text-xs text-neutral-500">
                Post-trade cash: {pkr(result.post_trade.cash)} ({pct(result.post_trade.cash_fraction)} of{' '}
                {pkr(result.post_trade.total_value)}).
              </p>
            </div>
          </div>
        </Section>
      )}
    </div>
  )
}
