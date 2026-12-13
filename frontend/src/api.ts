// API client for the PSX RiskGuard backend (Stage 5 API, roadmap §10).
// All ratios returned by the API are fractions (global rule 8); the UI
// formats them as percentages at display time only. VaR / CVaR /
// drawdown are positive loss fractions (global rule 7).

export interface Stock {
  symbol: string
  name: string
  sector: string
  last_close: number | null
  last_date: string | null
}

export interface Holding {
  symbol: string
  name: string
  sector: string
  quantity: number
  avg_cost: number
  last_close: number
  value: number
  weight: number
}

export interface Portfolio {
  portfolio_id: number
  name: string
  cash: number
  total_value: number
  cash_fraction: number
  holdings: Holding[]
  exposures: { stocks: Record<string, number>; sectors: Record<string, number>; cash: number }
  sector_allocation: Record<string, number>
}

export interface RiskHolding {
  symbol: string
  quantity: number
  last_close: number
  value: number
  sector: string
  weight: number
}

export interface RiskReport {
  portfolio_id: number
  name: string
  total_value: number
  cash: number
  cash_fraction: number
  holdings: RiskHolding[]
  exposures: { stocks: Record<string, number>; sectors: Record<string, number>; cash: number }
  annualized_vol: number
  var_95: number
  cvar_95: number
  max_drawdown: number
  hhi: number
  risk_score: number
  risk_contributions: Record<string, number>
  beta_vs_kse100: number | null
  beta_note: string
  lookback: { window: string; start: string | null; end: string | null; observations: number }
  data_version: string | null
}

export interface Policy {
  max_stock_exposure: number
  max_sector_exposure: number
  min_cash: number
  max_var_95: number | null
  max_drawdown: number | null
}

export interface PolicyVersion {
  version: number
  policy: Policy
  created_at: string
}

export interface Policies {
  portfolio_id: number
  current: PolicyVersion | null
  history: PolicyVersion[]
}

export interface PolicyPostResult {
  portfolio_id: number
  version: number
  policy: Policy
  warnings: string[]
}

export interface RuleResult {
  rule: string
  subject: string | null
  current_value: number | null
  post_trade_value: number | null
  limit: number | null
  passed: boolean | null
  excess: number | null
  status: string
}

export interface EvaluateResult {
  symbol: string
  side: string
  quantity: number
  price: number
  trade_value: number
  warnings: unknown[]
  decision: 'APPROVED' | 'REJECTED'
  reasons: string[]
  rules: RuleResult[]
  explanation: string
  post_trade: {
    total_value: number
    cash: number
    cash_fraction: number
    exposures: { stocks: Record<string, number>; sectors: Record<string, number> }
    holdings: { symbol: string; sector: string | null; quantity: number; value: number }[]
  }
  decision_id: number
  trade_id: number
  policy_id: number
  policy_version: number
  data_version: string
  model_version: string
}

export interface HistoryItem {
  decision_id: number
  trade_id: number
  portfolio_id: number
  symbol: string
  side: string
  quantity: number
  decision: string
  policy_version: number | null
  explanation: string
  data_version: string
  model_version: string
  created_at: string
}

export interface VerifyResult {
  decision_id: number
  status: 'match' | 'mismatch'
  reason: string
  stored_decision: string
  recomputed_decision: string
}

// ---- Stage 7: ML volatility forecasts (estimates, never trade rules) ----

export interface VolatilitySummaryItem {
  symbol: string
  as_of: string
  historical_volatility: number
  predicted_volatility_1d: number
  predicted_volatility_5d: number
  risk_classification: 'LOW' | 'MEDIUM' | 'HIGH'
  model_version: string
}

export interface VolatilitySummary {
  symbols: VolatilitySummaryItem[]
  model_version: string
  disclaimer: string
}

// ---- Stage 8: ML anomaly detection (statistical screen, never trade rules) ----
// Anomaly scores are relative outlier rankings, NOT probabilities.

export interface AnomalyItem {
  symbol: string
  date: string
  anomaly_score: number
  score_percentile: number
  severity: 'LOW' | 'MEDIUM' | 'HIGH'
  category: string
  features: Record<string, number>
  context: { gap_days: number; close: number }
  explanation: string
}

export interface AnomalySymbolSummary {
  symbol: string
  total_anomalies: number
  by_severity: Record<string, number>
  by_category: Record<string, number>
  last_anomaly: {
    date: string
    anomaly_score: number
    severity: string
    category: string
  } | null
}

export interface AnomalySummary {
  symbols: AnomalySymbolSummary[]
  totals: {
    anomalies: number
    by_severity: Record<string, number>
    by_category: Record<string, number>
  }
  by_year: { year: number; anomalies: number }[]
  recent_anomalies: AnomalyItem[]
  model_version: string
  score_note: string
  disclaimer: string
}

export interface AnomalySymbolResult {
  symbol: string
  as_of: string
  model_version: string
  model: string
  parameters: {
    contamination: number
    n_estimators: number
    random_state: number
    features: string[]
  }
  trained_on: {
    start: string
    end: string
    observations: number
    scorable_observations: number
  }
  summary: {
    total_anomalies: number
    by_severity: Record<string, number>
    by_category: Record<string, number>
    first_anomaly_date: string | null
    last_anomaly_date: string | null
  }
  anomalies: AnomalyItem[]
  score_note: string
  disclaimer: string
}

// ---- Stage 9: portfolio stress testing (hypothetical scenarios, read-only) ----
// Scenario losses are deterministic calculations under stated shock
// assumptions — NOT predictions. Amounts are PKR; ratios are fractions.

export interface StressScenario {
  scenario_id: string
  name: string
  type: 'market' | 'sector' | 'stock' | 'combined' | 'historical_stock'
  assumptions: string[]
  parameters: {
    market_shock: number
    sector_shocks: Record<string, number>
    stock_shocks: Record<string, number>
  }
}

export interface StressHoldingImpact {
  symbol: string
  sector: string
  quantity: number
  last_close: number
  value_before: number
  value_after: number
  loss: number
  loss_fraction: number
  weight_before: number
  weight_after: number
  shocks_applied: { market: number; sector: number; stock: number }
}

export interface StressSectorImpact {
  sector: string
  value_before: number
  value_after: number
  loss: number
  contribution_fraction: number
  exposure_before: number
  exposure_after: number
}

export interface StressResult {
  scenario_id: string
  name: string
  type: string
  assumptions: string[]
  portfolio_value_before: number
  portfolio_value_after: number
  loss: number
  loss_fraction: number
  cash: number
  holdings: StressHoldingImpact[]
  sectors: StressSectorImpact[]
  exposures_after: {
    stocks: Record<string, number>
    sectors: Record<string, number>
    cash: number
  }
  worst_holding: { symbol: string; sector: string; loss: number; loss_fraction: number } | null
  largest_sector_contribution: {
    sector: string
    loss: number
    contribution_fraction: number
  } | null
  metrics_not_recalculated: {
    var_95: number | null
    cvar_95: number | null
    max_drawdown: number | null
    note: string
  }
  calculated_at: string
}

export interface StressPortfolio {
  portfolio_id: number
  name: string
  cash: number
  total_value: number
  cash_fraction: number
  holdings: {
    symbol: string
    sector: string
    quantity: number
    last_close: number
    value: number
    weight: number
  }[]
  sector_allocation: Record<string, number>
  historical_context: {
    portfolio_max_drawdown: number
    lookback: { window: string; start: string | null; end: string | null; observations: number }
    per_stock_worst_drawdown: Record<
      string,
      { max_drawdown: number; peak_date: string | null; trough_date: string | null; observations: number } | null
    >
    note: string
  }
}

// ---- Stage 10: SHAP explainability (model behaviour, never causation) ----
// SHAP values are annualised-volatility fractions: 0.01 = one volatility
// percentage point. Positive pushed the model output above its base
// value; negative pushed it below.

export interface ShapContribution {
  rank: number
  feature: string
  label: string
  description: string
  feature_value: number
  shap_value: number
  direction: 'increases_forecast' | 'decreases_forecast' | 'negligible'
  share_of_absolute_contribution: number
}

export interface LocalExplanation {
  symbol: string
  horizon_days: number
  as_of: string
  model: string
  model_version: string
  explainer: string
  explanation_version: string
  shap_version: string
  data_fingerprint: string
  trained_on: {
    production_fit_start: string
    production_fit_end: string
    production_fit_rows: number
    dataset_rows: number
  }
  base_value: number
  raw_model_output: number
  predicted_volatility: number
  clipping_applied: boolean
  additivity_error: number
  contributions: ShapContribution[]
  interpretation: string
  disclaimer: string
}

export interface GlobalFeatureImportance {
  rank: number
  feature: string
  label: string
  description: string
  mean_absolute_shap: number
  mean_signed_shap: number
  median_absolute_shap: number
  std_shap: number
  min_shap: number
  max_shap: number
  positive_share: number
  importance_share: number
}

export interface GlobalExplanation {
  symbol: string
  horizon_days: number
  as_of: string
  model: string
  model_version: string
  explainer: string
  explanation_version: string
  shap_version: string
  data_fingerprint: string
  trained_on: LocalExplanation['trained_on']
  sample: {
    kind: string
    start: string
    end: string
    rows: number
    excluded_from_production_training: boolean
  }
  base_value: number
  mean_raw_model_output: number
  max_additivity_error: number
  features: GlobalFeatureImportance[]
  summary_points: {
    feature: string
    date: string
    shap_value: number
    feature_value: number
    feature_percentile: number
  }[]
  summary_points_sampled_from_rows: number
  interpretation: string
  disclaimer: string
}

export class ApiClientError extends Error {
  code: string
  constructor(message: string, code = 'network_error') {
    super(message)
    this.code = code
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response
  try {
    res = await fetch(path, {
      headers: { 'Content-Type': 'application/json' },
      ...init,
    })
  } catch {
    throw new ApiClientError(
      'Cannot reach the API. Is the backend running on port 8000?',
      'network_error',
    )
  }
  if (!res.ok) {
    let message = `Request failed (${res.status})`
    let code = 'http_error'
    try {
      const body: unknown = await res.json()
      const err = (body as { error?: { code?: string; message?: string; details?: { field: string; message: string }[] } }).error
      if (err) {
        code = err.code ?? code
        message = err.message ?? message
        if (err.details && err.details.length > 0) {
          message += ': ' + err.details.map((d) => `${d.field} — ${d.message}`).join('; ')
        }
      }
    } catch {
      // keep the generic message
    }
    throw new ApiClientError(message, code)
  }
  return (await res.json()) as T
}

export const api = {
  stocks: () => request<Stock[]>('/api/market/stocks'),
  portfolio: () => request<Portfolio>('/api/portfolio'),
  risk: () => request<RiskReport>('/api/risk/portfolio'),
  policies: () => request<Policies>('/api/policies'),
  postPolicy: (policy: Policy) =>
    request<PolicyPostResult>('/api/policies', { method: 'POST', body: JSON.stringify(policy) }),
  editHolding: (symbol: string, quantity: number) =>
    request<Portfolio>('/api/portfolio/holdings', {
      method: 'POST',
      body: JSON.stringify({ symbol, quantity }),
    }),
  evaluate: (body: { symbol: string; side: string; quantity?: number; value?: number }) =>
    request<EvaluateResult>('/api/trades/evaluate', { method: 'POST', body: JSON.stringify(body) }),
  history: (limit = 50) => request<HistoryItem[]>(`/api/trades/history?limit=${limit}`),
  volatilityForecasts: () => request<VolatilitySummary>('/api/ml/volatility'),
  anomalySummary: (recentLimit = 10) =>
    request<AnomalySummary>(`/api/ml/anomalies?recent_limit=${recentLimit}`),
  anomaliesForSymbol: (symbol: string, limit = 20) =>
    request<AnomalySymbolResult>(`/api/ml/anomalies/${symbol}?limit=${limit}`),
  localExplanation: (symbol: string, horizonDays: number) =>
    request<LocalExplanation>(
      `/api/ml/volatility/${symbol}/explanation?horizon_days=${horizonDays}`,
    ),
  globalExplanation: (symbol: string, horizonDays: number) =>
    request<GlobalExplanation>(
      `/api/ml/volatility/${symbol}/explanation/global?horizon_days=${horizonDays}`,
    ),
  verify: (decisionId: number) => request<VerifyResult>(`/api/trades/${decisionId}/verify`),
  stressScenarios: () =>
    request<{ portfolio_id: number; scenarios: StressScenario[]; note: string }>(
      '/api/stress/scenarios',
    ),
  stressPortfolio: () => request<StressPortfolio>('/api/stress/portfolio'),
  stressRun: (body: {
    scenario_id?: string
    type?: string
    magnitude?: number
    sector?: string
    symbol?: string
  }) => request<StressResult>('/api/stress/run', { method: 'POST', body: JSON.stringify(body) }),
  stressCombined: (body: {
    name?: string
    market_shock?: number
    sector_shocks?: Record<string, number>
    stock_shocks?: Record<string, number>
  }) =>
    request<StressResult>('/api/stress/combined', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
}

// ---------- formatting (UI only; the API speaks fractions) ----------
export const pct = (fraction: number | null | undefined, digits = 2): string =>
  fraction === null || fraction === undefined || Number.isNaN(fraction)
    ? '—'
    : `${(fraction * 100).toFixed(digits)}%`

export const pkr = (value: number | null | undefined): string =>
  value === null || value === undefined || Number.isNaN(value)
    ? '—'
    : `PKR ${value.toLocaleString('en-US', { maximumFractionDigits: 2, minimumFractionDigits: 2 })}`

export const num = (value: number | null | undefined, digits = 2): string =>
  value === null || value === undefined || Number.isNaN(value)
    ? '—'
    : value.toLocaleString('en-US', { maximumFractionDigits: digits, minimumFractionDigits: 0 })

export const ruleLabel = (rule: RuleResult): string => {
  const names: Record<string, string> = {
    max_stock_exposure: 'Max single-stock exposure',
    max_sector_exposure: 'Max sector exposure',
    min_cash: 'Minimum cash',
    max_var_95: 'Max portfolio VaR (95%, 1-day)',
    max_drawdown: 'Max drawdown',
    insufficient_cash: 'Sufficient cash',
    insufficient_shares: 'Sufficient shares',
  }
  const base = names[rule.rule] ?? rule.rule
  return rule.subject ? `${base} — ${rule.subject}` : base
}
