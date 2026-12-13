import { useCallback, useEffect, useState } from 'react'
import { Bar, BarChart, CartesianGrid, Cell, Pie, PieChart, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis, ZAxis } from 'recharts'
import { api, pct, pkr, type AnomalySummary, type GlobalExplanation, type HistoryItem, type LocalExplanation, type Policies, type RiskReport, type Stock, type StressPortfolio, type StressResult, type StressScenario, type VolatilitySummary } from '../api'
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

      <ExplainableAiSection />

      <AnomalyDetectionSection />

      <StressTestingSection />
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

// Stage 10 (additive): SHAP explanations of the Stage 7 volatility
// forecasts. Fetches independently with its own loading/error state
// — if SHAP is unavailable only this section shows a message.
// SHAP values explain model behaviour, not causation, and never
// influence trade decisions.
const shapPts = (fraction: number): string =>
  `${fraction >= 0 ? '+' : ''}${(fraction * 100).toFixed(2)} pts`

function ExplainableAiSection() {
  const [stocks, setStocks] = useState<Stock[]>([])
  const [symbol, setSymbol] = useState<string>('')
  const [horizon, setHorizon] = useState<number>(1)
  const [local, setLocal] = useState<LocalExplanation | null>(null)
  const [global, setGlobal] = useState<GlobalExplanation | null>(null)
  const [failed, setFailed] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    api
      .stocks()
      .then((list) => {
        setStocks(list)
        // D4: OGDC by default when available, else the first symbol.
        setSymbol((current) =>
          current || (list.some((s) => s.symbol === 'OGDC') ? 'OGDC' : (list[0]?.symbol ?? '')),
        )
      })
      .catch(() => setFailed('Could not load the stock list for explanations.'))
  }, [])

  useEffect(() => {
    if (!symbol) return
    let cancelled = false
    setLoading(true)
    setFailed(null)
    Promise.all([
      api.localExplanation(symbol, horizon),
      api.globalExplanation(symbol, horizon),
    ])
      .then(([l, g]) => {
        if (cancelled) return
        setLocal(l)
        setGlobal(g)
      })
      .catch((err: unknown) => {
        if (cancelled) return
        setLocal(null)
        setGlobal(null)
        setFailed(
          err instanceof Error
            ? err.message
            : 'Explanations are unavailable right now.',
        )
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [symbol, horizon])

  const localTop = local ? [...local.contributions].slice(0, 10).reverse() : []
  const globalTop = global ? [...global.features].slice(0, 10).reverse() : []
  const summaryData = global
    ? global.summary_points.map((p) => ({
        x: p.shap_value * 100,
        y: global.features.find((f) => f.feature === p.feature)?.label ?? p.feature,
        percentile: p.feature_percentile,
        feature: p.feature,
        date: p.date,
      }))
    : []
  const summaryLabels = global
    ? global.features.slice(0, 8).map((f) => f.label).reverse()
    : []

  return (
    <Section title="Explainable AI — why the volatility model forecast this (Stage 10)">
      <div className="mb-3 flex flex-wrap items-center gap-3">
        <label className="text-sm text-neutral-300">
          Stock{' '}
          <select
            className="rounded border border-neutral-700 bg-neutral-900 px-2 py-1 text-neutral-100"
            value={symbol}
            onChange={(e) => setSymbol(e.target.value)}
          >
            {stocks.map((s) => (
              <option key={s.symbol} value={s.symbol}>
                {s.symbol}
              </option>
            ))}
          </select>
        </label>
        <div className="flex gap-1">
          {[
            { days: 1, label: 'Next day (1d)' },
            { days: 5, label: 'Next 5 days (5d)' },
          ].map((h) => (
            <button
              key={h.days}
              onClick={() => setHorizon(h.days)}
              className={`rounded px-3 py-1 text-sm ${
                horizon === h.days
                  ? 'bg-sky-800 text-sky-100'
                  : 'bg-neutral-800 text-neutral-300'
              }`}
            >
              {h.label}
            </button>
          ))}
        </div>
      </div>

      {failed ? (
        <Empty>
          Explanations unavailable: {failed} The rest of the dashboard is unaffected.
        </Empty>
      ) : loading || !local || !global ? (
        <Loading label="Computing SHAP explanations…" />
      ) : (
        <>
          <p className="text-sm text-neutral-300">
            {local.symbol} {local.horizon_days === 1 ? 'next-day' : 'next-5-day'} forecast:{' '}
            <strong className="text-neutral-100">{pct(local.predicted_volatility)}</strong>{' '}
            annualised volatility (as of {local.as_of}, model {local.model_version}, base value{' '}
            {pct(local.base_value)}).
            {local.clipping_applied &&
              ' Note: the raw model output was negative and Stage 7 floors the displayed forecast at zero; SHAP reconstructs the unclipped output.'}
          </p>
          <p className="mt-1 text-xs text-neutral-500">
            Bars show how each input moved the model's forecast away from its base value, in
            volatility percentage points. This explains the model, not what caused or will cause
            market volatility.
          </p>

          <h3 className="mt-4 text-sm font-semibold text-neutral-200">
            Top contributors to this forecast
          </h3>
          <div className="h-72 rounded-lg border border-neutral-800 bg-neutral-900 p-2">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={localTop} layout="vertical" margin={{ left: 40, right: 30 }}>
                <CartesianGrid stroke="#262626" />
                <XAxis
                  type="number"
                  tick={{ fill: '#a3a3a3', fontSize: 11 }}
                  label={{ value: 'SHAP contribution (volatility pts)', fill: '#a3a3a3', fontSize: 11, position: 'insideBottom', offset: -2 }}
                />
                <YAxis type="category" dataKey="label" width={190} tick={{ fill: '#d4d4d4', fontSize: 11 }} />
                <Tooltip
                  formatter={(value, _name, item) => [
                    shapPts(typeof value === 'number' ? value / 100 : 0),
                    (item?.payload as { feature?: string })?.feature ?? 'SHAP',
                  ]}
                  contentStyle={{ backgroundColor: '#171717', border: '1px solid #404040', color: '#f5f5f5' }}
                />
                <Bar dataKey={(d: { shap_value: number }) => d.shap_value * 100}>
                  {localTop.map((c) => (
                    <Cell key={c.feature} fill={c.shap_value >= 0 ? '#f87171' : '#38bdf8'} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>

          <div className="mt-3 overflow-x-auto rounded-lg border border-neutral-800">
            <table className="w-full text-left text-sm">
              <thead className="bg-neutral-800/60 text-xs uppercase text-neutral-400">
                <tr>
                  <th className="px-3 py-2">#</th>
                  <th className="px-3 py-2">Feature</th>
                  <th className="px-3 py-2">Value</th>
                  <th className="px-3 py-2">SHAP contribution</th>
                  <th className="px-3 py-2">Direction</th>
                </tr>
              </thead>
              <tbody>
                {local.contributions.map((c) => (
                  <tr key={c.feature} className="border-t border-neutral-800">
                    <td className="px-3 py-2 text-neutral-400">{c.rank}</td>
                    <td className="px-3 py-2 text-neutral-200">
                      {c.label}{' '}
                      <span className="text-xs text-neutral-500">({c.feature})</span>
                    </td>
                    <td className="px-3 py-2 text-neutral-300">{c.feature_value.toFixed(4)}</td>
                    <td className="px-3 py-2 text-neutral-300">{shapPts(c.shap_value)}</td>
                    <td className="px-3 py-2 text-neutral-300">
                      {c.direction === 'increases_forecast'
                        ? 'Pushed forecast up'
                        : c.direction === 'decreases_forecast'
                          ? 'Pushed forecast down'
                          : 'Negligible'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <h3 className="mt-5 text-sm font-semibold text-neutral-200">
            Global feature importance ({global.sample.rows} test-split days,{' '}
            {global.sample.start} to {global.sample.end})
          </h3>
          <p className="mt-1 text-xs text-neutral-500">
            Mean absolute SHAP value on the chronological test split — days the production model
            was not trained on. This describes model reliance on that sample, not causation.
          </p>
          <div className="h-72 rounded-lg border border-neutral-800 bg-neutral-900 p-2">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={globalTop} layout="vertical" margin={{ left: 40, right: 30 }}>
                <CartesianGrid stroke="#262626" />
                <XAxis
                  type="number"
                  tick={{ fill: '#a3a3a3', fontSize: 11 }}
                  label={{ value: 'Mean |SHAP| (volatility pts)', fill: '#a3a3a3', fontSize: 11, position: 'insideBottom', offset: -2 }}
                />
                <YAxis type="category" dataKey="label" width={190} tick={{ fill: '#d4d4d4', fontSize: 11 }} />
                <Tooltip
                  formatter={(value, _name, item) => [
                    `${typeof value === 'number' ? value.toFixed(2) : '—'} pts`,
                    (item?.payload as { feature?: string })?.feature ?? 'Mean |SHAP|',
                  ]}
                  contentStyle={{ backgroundColor: '#171717', border: '1px solid #404040', color: '#f5f5f5' }}
                />
                <Bar dataKey={(d: { mean_absolute_shap: number }) => d.mean_absolute_shap * 100} fill="#a78bfa" />
              </BarChart>
            </ResponsiveContainer>
          </div>

          <h3 className="mt-5 text-sm font-semibold text-neutral-200">
            Summary plot — top 8 features, one dot per sampled test day
          </h3>
          <p className="mt-1 text-xs text-neutral-500">
            Each dot is one test-split day: its position is that feature's SHAP contribution for
            that day; colour shows whether the feature value itself was low (blue) or high (red)
            within the sample.
          </p>
          <div className="h-72 rounded-lg border border-neutral-800 bg-neutral-900 p-2">
            <ResponsiveContainer width="100%" height="100%">
              <ScatterChart margin={{ left: 40, right: 30, bottom: 10 }}>
                <CartesianGrid stroke="#262626" />
                <XAxis
                  type="number"
                  dataKey="x"
                  tick={{ fill: '#a3a3a3', fontSize: 11 }}
                  label={{ value: 'SHAP contribution (volatility pts)', fill: '#a3a3a3', fontSize: 11, position: 'insideBottom', offset: -2 }}
                />
                <YAxis
                  type="category"
                  dataKey="y"
                  domain={summaryLabels}
                  width={190}
                  tick={{ fill: '#d4d4d4', fontSize: 11 }}
                />
                <ZAxis range={[14, 14]} />
                <Tooltip
                  formatter={(value, name) => [
                    typeof value === 'number' ? value.toFixed(2) : String(value),
                    name === 'x' ? 'SHAP (pts)' : 'Feature',
                  ]}
                  contentStyle={{ backgroundColor: '#171717', border: '1px solid #404040', color: '#f5f5f5' }}
                />
                <Scatter data={summaryData}>
                  {summaryData.map((p, i) => (
                    <Cell
                      key={i}
                      fill={`rgb(${Math.round(56 + p.percentile * 192)}, ${Math.round(120 - p.percentile * 50)}, ${Math.round(248 - p.percentile * 180)})`}
                      fillOpacity={0.55}
                    />
                  ))}
                </Scatter>
              </ScatterChart>
            </ResponsiveContainer>
          </div>

          <div className="mt-3 overflow-x-auto rounded-lg border border-neutral-800">
            <table className="w-full text-left text-sm">
              <thead className="bg-neutral-800/60 text-xs uppercase text-neutral-400">
                <tr>
                  <th className="px-3 py-2">#</th>
                  <th className="px-3 py-2">Feature</th>
                  <th className="px-3 py-2">Mean |SHAP|</th>
                  <th className="px-3 py-2">Mean signed</th>
                  <th className="px-3 py-2">Importance share</th>
                  <th className="px-3 py-2">Days pushed up</th>
                </tr>
              </thead>
              <tbody>
                {global.features.map((f) => (
                  <tr key={f.feature} className="border-t border-neutral-800">
                    <td className="px-3 py-2 text-neutral-400">{f.rank}</td>
                    <td className="px-3 py-2 text-neutral-200">
                      {f.label}{' '}
                      <span className="text-xs text-neutral-500">({f.feature})</span>
                    </td>
                    <td className="px-3 py-2 text-neutral-300">
                      {(f.mean_absolute_shap * 100).toFixed(2)} pts
                    </td>
                    <td className="px-3 py-2 text-neutral-300">{shapPts(f.mean_signed_shap)}</td>
                    <td className="px-3 py-2 text-neutral-300">{pct(f.importance_share, 1)}</td>
                    <td className="px-3 py-2 text-neutral-300">{pct(f.positive_share, 0)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <p className="mt-2 text-xs text-neutral-500">
            Method: Tree SHAP (path-dependent, raw output), SHAP {local.shap_version}, explanation{' '}
            {local.explanation_version}. {local.interpretation} {local.disclaimer}
          </p>
        </>
      )}
    </Section>
  )
}

// Stage 8 (additive): Isolation Forest anomaly detection over the
// stored history. Like the Stage 7 section, this fetches
// independently of the main Dashboard data — if the ML endpoint is
// unavailable the section shows its own message and the rest of the
// Dashboard is unaffected. Scores are relative outlier rankings,
// NOT probabilities, and a flag is not evidence of wrongdoing; the
// section prints the API's score note and disclaimer verbatim.
const ANOMALY_CATEGORY_LABELS: Record<string, string> = {
  price_move: 'Unusual price move',
  volume_spike: 'Volume spike',
  volatility_spike: 'Volatility spike',
  price_volume: 'Price–volume relationship',
  combination: 'Unusual combination of features',
}

function SeverityBadge({ severity }: { severity: string }) {
  return (
    <span
      className={`rounded px-2 py-0.5 text-xs font-semibold ${
        severity === 'HIGH'
          ? 'bg-red-950 text-red-300'
          : severity === 'MEDIUM'
            ? 'bg-amber-950 text-amber-300'
            : 'bg-emerald-950 text-emerald-300'
      }`}
    >
      {severity}
    </span>
  )
}

function AnomalyDetectionSection() {
  const [summary, setSummary] = useState<AnomalySummary | null>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    api
      .anomalySummary()
      .then(setSummary)
      .catch(() => setFailed(true))
  }, [])

  const total = summary?.totals.anomalies ?? 0
  const severityBars =
    summary && total > 0
      ? (['HIGH', 'MEDIUM', 'LOW'] as const).map((level) => ({
          label: `${level} severity`,
          fraction: (summary.totals.by_severity[level] ?? 0) / total,
        }))
      : []

  return (
    <Section title="Anomaly detection (Stage 8 — statistical screen)">
      {failed ? (
        <Empty>Anomaly detection is unavailable right now. The rest of the dashboard is unaffected.</Empty>
      ) : !summary ? (
        <Loading label="Detecting anomalies in stored history…" />
      ) : summary.symbols.length === 0 ? (
        <Empty>No symbol has enough history for anomaly detection.</Empty>
      ) : (
        <>
          <h3 className="mb-2 text-sm font-semibold text-neutral-200">Recent anomalies</h3>
          {summary.recent_anomalies.length === 0 ? (
            <Empty>No anomalies have been flagged in the stored history.</Empty>
          ) : (
            <ul className="space-y-2">
              {summary.recent_anomalies.map((a) => (
                <li
                  key={`${a.symbol}-${a.date}`}
                  className="rounded-lg border border-neutral-800 bg-neutral-900 p-3 text-sm"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-medium text-neutral-100">{a.symbol}</span>
                    <span className="text-neutral-400">{a.date}</span>
                    <SeverityBadge severity={a.severity} />
                    <span className="text-xs text-neutral-400">
                      {ANOMALY_CATEGORY_LABELS[a.category] ?? a.category} · score percentile{' '}
                      {(a.score_percentile * 100).toFixed(1)}%
                    </span>
                  </div>
                  <p className="mt-1 text-neutral-300">{a.explanation}</p>
                </li>
              ))}
            </ul>
          )}

          <h3 className="mb-2 mt-6 text-sm font-semibold text-neutral-200">Anomalies by stock</h3>
          <div className="overflow-x-auto rounded-lg border border-neutral-800">
            <table className="w-full text-left text-sm">
              <thead className="bg-neutral-800/60 text-xs uppercase text-neutral-400">
                <tr>
                  <th className="px-3 py-2">Symbol</th>
                  <th className="px-3 py-2">Total flagged</th>
                  <th className="px-3 py-2">HIGH</th>
                  <th className="px-3 py-2">MEDIUM</th>
                  <th className="px-3 py-2">LOW</th>
                  <th className="px-3 py-2">Most recent</th>
                </tr>
              </thead>
              <tbody>
                {summary.symbols.map((s) => (
                  <tr key={s.symbol} className="border-t border-neutral-800">
                    <td className="px-3 py-2 font-medium text-neutral-100">{s.symbol}</td>
                    <td className="px-3 py-2 text-neutral-300">{s.total_anomalies}</td>
                    <td className="px-3 py-2 text-neutral-300">{s.by_severity.HIGH ?? 0}</td>
                    <td className="px-3 py-2 text-neutral-300">{s.by_severity.MEDIUM ?? 0}</td>
                    <td className="px-3 py-2 text-neutral-300">{s.by_severity.LOW ?? 0}</td>
                    <td className="px-3 py-2 text-neutral-300">{s.last_anomaly?.date ?? '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="mt-6 grid gap-6 lg:grid-cols-2">
            <div>
              <h3 className="mb-2 text-sm font-semibold text-neutral-200">Severity distribution</h3>
              <div className="rounded-lg border border-neutral-800 bg-neutral-900 p-4">
                <FractionBars data={severityBars} />
                <p className="mt-3 text-xs text-neutral-500">
                  Severity bands are heuristic percentile bands of the anomaly score within each
                  stock's own history (HIGH ≥ 99.5th percentile, MEDIUM ≥ 99.0th) — display labels,
                  not policy limits. {total.toLocaleString()} flagged days in total.
                </p>
              </div>
            </div>
            <div>
              <h3 className="mb-2 text-sm font-semibold text-neutral-200">Anomalies by year</h3>
              <div className="h-64 rounded-lg border border-neutral-800 bg-neutral-900 p-2">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={summary.by_year}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#262626" />
                    <XAxis dataKey="year" stroke="#a3a3a3" fontSize={12} />
                    <YAxis stroke="#a3a3a3" fontSize={12} allowDecimals={false} />
                    <Tooltip
                      formatter={(value) => [value, 'Flagged days']}
                      contentStyle={{ backgroundColor: '#171717', border: '1px solid #404040', color: '#f5f5f5' }}
                    />
                    <Bar dataKey="anomalies" fill="#38bdf8" />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          </div>

          <p className="mt-3 text-xs text-neutral-500">
            Model: {summary.model_version} (Isolation Forest per stock, trained on each symbol's stored
            history). {summary.score_note} {summary.disclaimer}
          </p>
        </>
      )}
    </Section>
  )
}

// Stage 9 (additive): portfolio stress testing. Deterministic
// hypothetical scenarios computed read-only by the backend — NOT
// predictions, and never connected to trade approval. Like the
// Stage 7/8 sections, this fetches independently of the main
// Dashboard data: a stress-endpoint failure shows its own message
// and leaves the rest of the Dashboard unaffected.
const STRESS_TYPE_LABELS: Record<string, string> = {
  market: 'Market-wide shocks',
  sector: 'Sector shocks',
  stock: 'Single-stock shocks',
  combined: 'Combined scenarios',
  historical_stock: 'Historical stock scenarios (observed declines)',
}

function StressTestingSection() {
  const [portfolio, setPortfolio] = useState<StressPortfolio | null>(null)
  const [scenarios, setScenarios] = useState<StressScenario[]>([])
  const [selectedId, setSelectedId] = useState<string>('')
  const [result, setResult] = useState<StressResult | null>(null)
  const [chartData, setChartData] = useState<{ name: string; loss_pct: number; loss: number }[]>([])
  const [failed, setFailed] = useState(false)
  const [running, setRunning] = useState(false)
  const [runError, setRunError] = useState<string | null>(null)

  useEffect(() => {
    Promise.all([api.stressPortfolio(), api.stressScenarios()])
      .then(([p, s]) => {
        setPortfolio(p)
        setScenarios(s.scenarios)
        if (s.scenarios.length > 0) setSelectedId(s.scenarios[0].scenario_id)
        // Comparison chart: headline scenarios (all types except the
        // per-stock magnitude variants, which are run via the selector).
        const headline = s.scenarios.filter((x) => x.type !== 'stock')
        return Promise.all(
          headline.map((x) =>
            api
              .stressRun({ scenario_id: x.scenario_id })
              .then((r) => ({ name: x.scenario_id, loss_pct: r.loss_fraction * 100, loss: r.loss }))
              .catch(() => null),
          ),
        )
      })
      .then((rows) => {
        if (rows) setChartData(rows.filter((r): r is NonNullable<typeof r> => r !== null))
      })
      .catch(() => setFailed(true))
  }, [])

  const run = () => {
    if (!selectedId) return
    setRunning(true)
    setRunError(null)
    api
      .stressRun({ scenario_id: selectedId })
      .then(setResult)
      .catch((e: Error) => setRunError(e.message))
      .finally(() => setRunning(false))
  }

  const selected = scenarios.find((s) => s.scenario_id === selectedId)
  const types = [...new Set(scenarios.map((s) => s.type))]

  return (
    <Section title="Portfolio Stress Testing">
      <p className="mb-3 rounded-lg border border-amber-900 bg-amber-950/40 p-3 text-sm text-amber-200">
        Scenario estimates are hypothetical stress calculations, not predictions of future market
        performance.
      </p>
      {failed ? (
        <Empty>Stress testing is unavailable right now. The rest of the dashboard is unaffected.</Empty>
      ) : !portfolio ? (
        <Loading label="Loading stress-testing scenarios…" />
      ) : portfolio.holdings.length === 0 ? (
        <Empty>
          This portfolio has no holdings, so there is nothing to stress. Add holdings first, then
          run a scenario.
        </Empty>
      ) : (
        <>
          <div className="mb-4 grid gap-3 sm:grid-cols-3">
            <Stat label="Current portfolio value" value={pkr(portfolio.total_value)} />
            <Stat label="Cash (not shocked)" value={pkr(portfolio.cash)} sub={pct(portfolio.cash_fraction)} />
            <Stat
              label="Worst observed portfolio drawdown (history)"
              value={pct(portfolio.historical_context.portfolio_max_drawdown)}
              sub="Observed history — context only, not a scenario"
            />
          </div>

          <div className="flex flex-wrap items-end gap-3">
            <label className="flex flex-col gap-1 text-sm text-neutral-300">
              Scenario (type and magnitude)
              <select
                className="rounded-lg border border-neutral-700 bg-neutral-900 px-3 py-2 text-neutral-100"
                value={selectedId}
                onChange={(e) => setSelectedId(e.target.value)}
              >
                {types.map((t) => (
                  <optgroup key={t} label={STRESS_TYPE_LABELS[t] ?? t}>
                    {scenarios
                      .filter((s) => s.type === t)
                      .map((s) => (
                        <option key={s.scenario_id} value={s.scenario_id}>
                          {s.name}
                        </option>
                      ))}
                  </optgroup>
                ))}
              </select>
            </label>
            <button
              className="rounded-lg bg-sky-600 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50"
              onClick={run}
              disabled={running || !selectedId}
            >
              {running ? 'Running…' : 'Run stress test'}
            </button>
          </div>
          {selected && (
            <p className="mt-2 text-xs text-neutral-500">
              Assumptions: {selected.assumptions.join(' ')}
            </p>
          )}
          {runError && (
            <div className="mt-3">
              <ErrorBox error={new Error(runError)} />
            </div>
          )}

          {result && (
            <div className="mt-5">
              <div className="grid gap-3 sm:grid-cols-3">
                <Stat label="Scenario loss" value={pkr(result.loss)} sub={pct(result.loss_fraction)} />
                <Stat label="Value before stress" value={pkr(result.portfolio_value_before)} />
                <Stat label="Value after stress" value={pkr(result.portfolio_value_after)} />
              </div>
              <p className="mt-2 text-xs text-neutral-500">
                Worst-affected holding:{' '}
                {result.worst_holding
                  ? `${result.worst_holding.symbol} (${pkr(result.worst_holding.loss)} scenario loss)`
                  : '—'}
                {' · '}Largest sector contribution:{' '}
                {result.largest_sector_contribution
                  ? `${result.largest_sector_contribution.sector} (${pct(result.largest_sector_contribution.contribution_fraction)} of the scenario loss)`
                  : '—'}
                {' · '}
                {result.metrics_not_recalculated.note}
              </p>

              <h3 className="mb-2 mt-5 text-sm font-semibold text-neutral-200">Holding-level impact</h3>
              <div className="overflow-x-auto rounded-lg border border-neutral-800">
                <table className="w-full text-left text-sm">
                  <thead className="bg-neutral-800/60 text-xs uppercase text-neutral-400">
                    <tr>
                      <th className="px-3 py-2">Symbol</th>
                      <th className="px-3 py-2">Sector</th>
                      <th className="px-3 py-2">Value before</th>
                      <th className="px-3 py-2">Value after</th>
                      <th className="px-3 py-2">Scenario loss</th>
                      <th className="px-3 py-2">Loss %</th>
                    </tr>
                  </thead>
                  <tbody>
                    {result.holdings.map((h) => (
                      <tr key={h.symbol} className="border-t border-neutral-800">
                        <td className="px-3 py-2 font-medium text-neutral-100">{h.symbol}</td>
                        <td className="px-3 py-2 text-neutral-300">{h.sector}</td>
                        <td className="px-3 py-2 text-neutral-300">{pkr(h.value_before)}</td>
                        <td className="px-3 py-2 text-neutral-300">{pkr(h.value_after)}</td>
                        <td className="px-3 py-2 text-neutral-300">{pkr(h.loss)}</td>
                        <td className="px-3 py-2 text-neutral-300">{pct(h.loss_fraction)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <h3 className="mb-2 mt-5 text-sm font-semibold text-neutral-200">Sector-level impact</h3>
              <div className="overflow-x-auto rounded-lg border border-neutral-800">
                <table className="w-full text-left text-sm">
                  <thead className="bg-neutral-800/60 text-xs uppercase text-neutral-400">
                    <tr>
                      <th className="px-3 py-2">Sector</th>
                      <th className="px-3 py-2">Value before</th>
                      <th className="px-3 py-2">Value after</th>
                      <th className="px-3 py-2">Scenario loss</th>
                      <th className="px-3 py-2">Share of total loss</th>
                    </tr>
                  </thead>
                  <tbody>
                    {result.sectors.map((s) => (
                      <tr key={s.sector} className="border-t border-neutral-800">
                        <td className="px-3 py-2 font-medium text-neutral-100">{s.sector}</td>
                        <td className="px-3 py-2 text-neutral-300">{pkr(s.value_before)}</td>
                        <td className="px-3 py-2 text-neutral-300">{pkr(s.value_after)}</td>
                        <td className="px-3 py-2 text-neutral-300">{pkr(s.loss)}</td>
                        <td className="px-3 py-2 text-neutral-300">{pct(s.contribution_fraction)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {chartData.length > 0 && (
            <>
              <h3 className="mb-2 mt-6 text-sm font-semibold text-neutral-200">
                Scenario loss comparison (headline scenarios)
              </h3>
              <div className="h-72 rounded-lg border border-neutral-800 bg-neutral-900 p-2">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={chartData}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#262626" />
                    <XAxis dataKey="name" stroke="#a3a3a3" fontSize={10} interval={0} angle={-30} textAnchor="end" height={70} />
                    <YAxis stroke="#a3a3a3" fontSize={12} tickFormatter={(v: number) => `${v.toFixed(1)}%`} />
                    <Tooltip
                      formatter={(value, _name, item) => [
                        `${Number(value).toFixed(2)}% (${pkr((item?.payload as { loss?: number })?.loss)})`,
                        'Scenario loss',
                      ]}
                      contentStyle={{ backgroundColor: '#171717', border: '1px solid #404040', color: '#f5f5f5' }}
                    />
                    <Bar dataKey="loss_pct" fill="#f59e0b" />
                  </BarChart>
                </ResponsiveContainer>
              </div>
              <p className="mt-2 text-xs text-neutral-500">
                Each bar is the scenario loss for that hypothetical scenario, as a percentage of
                the current portfolio value. Per-stock magnitude variants are available in the
                selector above and are not charted.
              </p>
            </>
          )}
        </>
      )}
    </Section>
  )
}
