import { useCallback, useEffect, useState } from 'react'
import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip } from 'recharts'
import { api, pct, pkr, type HistoryItem, type Policies, type RiskReport, type VolatilitySummary } from '../api'
import { DecisionBadge, Empty, ErrorBox, FractionBars, Loading, Section, Stat } from '../components'
import PolicyEditor from './PolicyEditor'

const PIE_COLOURS = ['#38bdf8', '#f59e0b', '#34d399', '#f472b6', '#a78bfa', '#facc15', '#94a3b8']

interface Alert {
  level: 'breach' | 'info'
  text: string
}

// Alerts are DERIVED in the browser, honestly, from API data only:
//  1. the current risk report's values compared with the current
//     policy's limits (a breach of a hard-rule limit by the portfolio
//     as it stands right now), and
//  2. the most recent stored decisions (rejections).
// Nothing is invented: if the API returns no breaches and no rejected
// decisions, the UI says so.
function deriveAlerts(risk: RiskReport, policies: Policies, history: HistoryItem[]): Alert[] {
  const alerts: Alert[] = []
  const current = policies.current?.policy
  if (current) {
    const v = policies.current?.version
    for (const [symbol, w] of Object.entries(risk.exposures.stocks)) {
      if (w > current.max_stock_exposure) {
        alerts.push({
          level: 'breach',
          text: `${symbol} exposure is ${pct(w)}, above the max single-stock limit of ${pct(current.max_stock_exposure)} (policy v${v}).`,
        })
      }
    }
    for (const [sector, w] of Object.entries(risk.exposures.sectors)) {
      if (w > current.max_sector_exposure) {
        alerts.push({
          level: 'breach',
          text: `${sector} sector exposure is ${pct(w)}, above the max sector limit of ${pct(current.max_sector_exposure)} (policy v${v}).`,
        })
      }
    }
    if (risk.cash_fraction < current.min_cash) {
      alerts.push({
        level: 'breach',
        text: `Cash is ${pct(risk.cash_fraction)}, below the minimum cash limit of ${pct(current.min_cash)} (policy v${v}).`,
      })
    }
    if (current.max_var_95 !== null && risk.var_95 > current.max_var_95) {
      alerts.push({
        level: 'breach',
        text: `Portfolio VaR (95%, 1-day) is ${pct(risk.var_95)}, above the limit of ${pct(current.max_var_95)} (policy v${v}).`,
      })
    }
    if (current.max_drawdown !== null && risk.max_drawdown > current.max_drawdown) {
      alerts.push({
        level: 'breach',
        text: `Historical max drawdown is ${pct(risk.max_drawdown)}, above the limit of ${pct(current.max_drawdown)} (policy v${v}). On the full-history lookback this portfolio breaches the drawdown limit as it stands, so default-policy evaluations can reject on drawdown as well as on exposure rules.`,
      })
    }
  }
  const rejected = history.filter((h) => h.decision === 'REJECTED').slice(0, 3)
  for (const r of rejected) {
    alerts.push({
      level: 'info',
      text: `Recent rejected decision #${r.decision_id}: ${r.side} ${r.quantity.toLocaleString()} ${r.symbol} (policy v${r.policy_version ?? '—'}).`,
    })
  }
  return alerts
}

export default function Dashboard() {
  const [risk, setRisk] = useState<RiskReport | null>(null)
  const [policies, setPolicies] = useState<Policies | null>(null)
  const [history, setHistory] = useState<HistoryItem[] | null>(null)
  const [error, setError] = useState<unknown>(null)

  const load = useCallback(() => {
    setError(null)
    Promise.all([api.risk(), api.policies(), api.history(10)])
      .then(([r, p, h]) => {
        setRisk(r)
        setPolicies(p)
        setHistory(h)
      })
      .catch(setError)
  }, [])

  useEffect(load, [load])

  if (error) return <ErrorBox error={error} onRetry={load} />
  if (!risk || !policies || !history) return <Loading label="Loading dashboard…" />

  const sectorData = [
    ...Object.entries(risk.exposures.sectors).map(([name, fraction]) => ({ name, fraction })),
    ...(risk.cash_fraction > 0 ? [{ name: 'Cash', fraction: risk.cash_fraction }] : []),
  ]
  const alerts = deriveAlerts(risk, policies, history)
  const recent = history.slice(0, 5)

  return (
    <div>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat label="Total value" value={pkr(risk.total_value)} sub={`${risk.name} · cash ${pkr(risk.cash)} (${pct(risk.cash_fraction)})`} />
        <Stat label="Risk score" value={`${risk.risk_score.toFixed(1)} / 100`} sub="Higher means riskier (Stage 3 formula)" />
        <Stat label="VaR (95%, 1-day)" value={pct(risk.var_95)} sub={`CVaR ${pct(risk.cvar_95)} · positive loss fractions`} />
        <Stat label="Volatility (annualised)" value={pct(risk.annualized_vol)} sub={`Max drawdown ${pct(risk.max_drawdown)}`} />
      </div>

      <Section title="Sector allocation">
        {sectorData.length === 0 ? (
          <Empty>No holdings yet, so there is no sector allocation.</Empty>
        ) : (
          <div className="grid gap-6 lg:grid-cols-2">
            <div className="h-64 rounded-lg border border-neutral-800 bg-neutral-900 p-2">
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie
                    data={sectorData}
                    dataKey="fraction"
                    nameKey="name"
                    innerRadius={55}
                    outerRadius={90}
                    paddingAngle={2}
                  >
                    {sectorData.map((d, i) => (
                      <Cell key={d.name} fill={PIE_COLOURS[i % PIE_COLOURS.length]} />
                    ))}
                  </Pie>
                  <Tooltip
                    formatter={(value) => [pct(typeof value === 'number' ? value : null), 'Share']}
                    contentStyle={{ backgroundColor: '#171717', border: '1px solid #404040', color: '#f5f5f5' }}
                  />
                </PieChart>
              </ResponsiveContainer>
            </div>
            <div className="rounded-lg border border-neutral-800 bg-neutral-900 p-4">
              <FractionBars data={sectorData.map((d) => ({ label: d.name, fraction: d.fraction }))} />
              <p className="mt-3 text-xs text-neutral-500">
                Lookback: {risk.lookback.window} ({risk.lookback.start} to {risk.lookback.end},{' '}
                {risk.lookback.observations.toLocaleString()} observations). Data version:{' '}
                {risk.data_version ?? '—'}. {risk.beta_note}
              </p>
            </div>
          </div>
        )}
      </Section>

      <Section title="Active alerts">
        {alerts.length === 0 ? (
          <Empty>
            No alerts: the portfolio is within every current policy limit and there are no recent
            rejected decisions.
          </Empty>
        ) : (
          <ul className="space-y-2">
            {alerts.map((a, i) => (
              <li
                key={i}
                className={`rounded-lg border p-3 text-sm ${
                  a.level === 'breach'
                    ? 'border-red-800 bg-red-950/50 text-red-200'
                    : 'border-neutral-800 bg-neutral-900 text-neutral-300'
                }`}
              >
                {a.text}
              </li>
            ))}
          </ul>
        )}
        <p className="mt-2 text-xs text-neutral-500">
          Alerts are derived from the current risk report, the current policy limits and the stored
          decision history returned by the API — nothing else.
        </p>
      </Section>

      <Section title="Recent decisions">
        {recent.length === 0 ? (
          <Empty>No trades have been evaluated yet. Use the Trade Simulator to evaluate one.</Empty>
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
                </tr>
              </thead>
              <tbody>
                {recent.map((h) => (
                  <tr key={h.decision_id} className="border-t border-neutral-800">
                    <td className="px-3 py-2 text-neutral-300">{h.decision_id}</td>
                    <td className="px-3 py-2 text-neutral-300">{new Date(h.created_at).toLocaleString()}</td>
                    <td className="px-3 py-2 text-neutral-200">
                      {h.side} {h.quantity.toLocaleString()} {h.symbol}
                    </td>
                    <td className="px-3 py-2">
                      <DecisionBadge decision={h.decision} />
                    </td>
                    <td className="px-3 py-2 text-neutral-300">v{h.policy_version ?? '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Section>

      <Section title="Policy editor">
        <PolicyEditor onSaved={load} />
      </Section>

      <VolatilityForecastSection />
    </div>
  )
}

// Stage 7 (additive): ML volatility forecasts. This section fetches
// independently of the main Dashboard data — if the ML endpoint is
// unavailable the section shows its own message and the rest of the
// Dashboard is unaffected. Forecasts are estimates for information
// only: they are not policy limits and never influence trade
// decisions (the backend policy engine does not read them).
function VolatilityForecastSection() {
  const [summary, setSummary] = useState<VolatilitySummary | null>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    api
      .volatilityForecasts()
      .then(setSummary)
      .catch(() => setFailed(true))
  }, [])

  return (
    <Section title="Volatility forecasts (Stage 7 — estimates)">
      {failed ? (
        <Empty>Volatility forecasts are unavailable right now. The rest of the dashboard is unaffected.</Empty>
      ) : !summary ? (
        <Loading label="Training volatility models and loading forecasts…" />
      ) : summary.symbols.length === 0 ? (
        <Empty>No symbol has enough history for a volatility forecast.</Empty>
      ) : (
        <>
          <div className="overflow-x-auto rounded-lg border border-neutral-800">
            <table className="w-full text-left text-sm">
              <thead className="bg-neutral-800/60 text-xs uppercase text-neutral-400">
                <tr>
                  <th className="px-3 py-2">Symbol</th>
                  <th className="px-3 py-2">Historical vol (21d)</th>
                  <th className="px-3 py-2">Predicted vol (next day)</th>
                  <th className="px-3 py-2">Predicted vol (next 5 days)</th>
                  <th className="px-3 py-2">Risk class (1d forecast)</th>
                </tr>
              </thead>
              <tbody>
                {summary.symbols.map((s) => (
                  <tr key={s.symbol} className="border-t border-neutral-800">
                    <td className="px-3 py-2 font-medium text-neutral-100">{s.symbol}</td>
                    <td className="px-3 py-2 text-neutral-300">{pct(s.historical_volatility)}</td>
                    <td className="px-3 py-2 text-neutral-300">{pct(s.predicted_volatility_1d)}</td>
                    <td className="px-3 py-2 text-neutral-300">{pct(s.predicted_volatility_5d)}</td>
                    <td className="px-3 py-2">
                      <span
                        className={`rounded px-2 py-0.5 text-xs font-semibold ${
                          s.risk_classification === 'HIGH'
                            ? 'bg-red-950 text-red-300'
                            : s.risk_classification === 'MEDIUM'
                              ? 'bg-amber-950 text-amber-300'
                              : 'bg-emerald-950 text-emerald-300'
                        }`}
                      >
                        {s.risk_classification}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mt-2 text-xs text-neutral-500">
            Model: {summary.model_version} (XGBoost, trained on each symbol's stored history). Risk classes
            use heuristic bands — LOW below 20%, MEDIUM 20–35%, HIGH above 35% annualised volatility — and are
            not policy limits. {summary.disclaimer}
          </p>
        </>
      )}
    </Section>
  )
}
