"""API routes: portfolio stress testing (Stage 9).

A deterministic scenario engine over the current demo portfolio —
hypothetical shocks, **not predictions**. These endpoints are
read-only: they perform no database writes, create no trades or
decisions, and their results are never read by the policy engine.
There is deliberately no scenario-history endpoint (no persistence
in this stage; see docs/STAGE9 notes in the README).

Conventions follow the rest of the API: amounts in PKR, ratios as
fractions (``loss_fraction``, never a percentage), errors in the one
consistent shape ``{"error": {"code", "message"}}``.

Shock inputs are *decline sizes* as positive fractions: a magnitude
of 0.20 means prices fall 20%. Each shock component must lie in
[0, 0.95]; anything else is a 422.
"""
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.common import ApiError, get_demo_portfolio, get_session
from app.risk import stress

router = APIRouter(prefix="/api/stress", tags=["stress"])


class RunScenarioIn(BaseModel):
    """Run one scenario: by catalogue id, or a typed single shock."""

    scenario_id: str | None = None
    type: str | None = None  # "market" | "sector" | "stock"
    magnitude: float | None = Field(default=None, gt=0, le=0.95)
    sector: str | None = None
    symbol: str | None = None


class CombinedIn(BaseModel):
    """A custom combined (multiplicative) scenario."""

    name: str | None = None
    market_shock: float = Field(default=0.0, ge=0, le=0.95)
    sector_shocks: dict[str, float] = Field(default_factory=dict)
    stock_shocks: dict[str, float] = Field(default_factory=dict)


def _state(session: Session):
    """(portfolio, report, positions, cash, drawdowns, catalogue)."""
    portfolio = get_demo_portfolio(session)
    try:
        report, positions, cash = stress.load_portfolio_state(
            session, portfolio)
    except ValueError as exc:
        raise ApiError(422, "missing_price_data", str(exc))
    drawdowns = stress.historical_drawdowns(
        session, [p["symbol"] for p in positions])
    catalogue = stress.scenario_catalogue(positions, drawdowns)
    return portfolio, report, positions, cash, drawdowns, catalogue


def _run(session: Session, entry, positions, cash):
    try:
        return stress.run_parameters(
            positions, cash,
            scenario_id=entry["scenario_id"], name=entry["name"],
            scenario_type=entry["type"],
            assumptions=entry["assumptions"],
            parameters=entry["parameters"],
        )
    except ValueError as exc:
        raise ApiError(422, "invalid_shock", str(exc))


@router.get("/scenarios")
def list_scenarios(session: Session = Depends(get_session)):
    """The predefined scenario catalogue for the current portfolio."""
    portfolio, report, positions, cash, drawdowns, catalogue = _state(session)
    return {
        "portfolio_id": portfolio.id,
        "scenarios": catalogue,
        "note": (
            "Scenario estimates are hypothetical stress calculations, "
            "not predictions of future market performance."
        ),
    }


@router.get("/portfolio")
def stress_portfolio_summary(session: Session = Depends(get_session)):
    """Baseline values for the stress section + historical context."""
    portfolio, report, positions, cash, drawdowns, catalogue = _state(session)
    return {
        "portfolio_id": portfolio.id,
        "name": portfolio.name,
        "cash": cash,
        "total_value": report["total_value"],
        "cash_fraction": report["cash_fraction"],
        "holdings": [
            {
                "symbol": p["symbol"],
                "sector": p["sector"] or stress.UNKNOWN_SECTOR,
                "quantity": p["quantity"],
                "last_close": p["last_close"],
                "value": p["value"],
                "weight": (
                    p["value"] / report["total_value"]
                    if report["total_value"] > 0 else 0.0
                ),
            }
            for p in positions
        ],
        "sector_allocation": {
            sector: sum(
                p["value"] for p in positions
                if (p["sector"] or stress.UNKNOWN_SECTOR) == sector
            ) / report["total_value"] if report["total_value"] > 0 else 0.0
            for sector in sorted(
                {p["sector"] or stress.UNKNOWN_SECTOR for p in positions}
            )
        },
        "historical_context": {
            "portfolio_max_drawdown": report["max_drawdown"],
            "lookback": report["lookback"],
            "per_stock_worst_drawdown": drawdowns,
            "note": (
                "Observed history, shown as context only: the "
                "portfolio figure is the worst peak-to-trough fall "
                "of the reconstructed portfolio value series over "
                "the lookback; per-stock figures are each stock's "
                "own worst observed decline. These are historical "
                "observations, not market-wide event claims — no "
                "KSE-100 index history exists in this system."
            ),
        },
    }


@router.post("/run")
def run_scenario(payload: RunScenarioIn,
                 session: Session = Depends(get_session)):
    """Run one predefined (by id) or typed (type + magnitude) scenario."""
    portfolio, report, positions, cash, drawdowns, catalogue = _state(session)

    if payload.scenario_id:
        entry = next(
            (e for e in catalogue
             if e["scenario_id"] == payload.scenario_id),
            None,
        )
        if entry is None:
            raise ApiError(
                404, "unknown_scenario",
                "unknown scenario_id: %s" % payload.scenario_id,
            )
        return _run(session, entry, positions, cash)

    if payload.type is None or payload.magnitude is None:
        raise ApiError(
            422, "validation_error",
            "provide either scenario_id, or type + magnitude",
        )
    magnitude = payload.magnitude
    if payload.type == "market":
        entry = {
            "scenario_id": "market_custom",
            "name": "Market-wide uniform shock -%g%%" % (magnitude * 100),
            "type": "market",
            "assumptions": [
                "Every holding falls by %g%% (uniform shock)."
                % (magnitude * 100),
                "Cash is not shocked.",
            ],
            "parameters": {"market_shock": magnitude,
                           "sector_shocks": {}, "stock_shocks": {}},
        }
    elif payload.type == "sector":
        if not payload.sector:
            raise ApiError(422, "validation_error",
                           "sector is required for a sector scenario")
        held_sectors = {p["sector"] or stress.UNKNOWN_SECTOR
                        for p in positions}
        if payload.sector not in held_sectors:
            raise ApiError(
                422, "unknown_sector",
                "sector %r is not present in this portfolio"
                % payload.sector,
            )
        entry = {
            "scenario_id": "sector_custom",
            "name": "%s sector shock -%g%%"
                    % (payload.sector, magnitude * 100),
            "type": "sector",
            "assumptions": [
                "Only holdings in the %s sector fall, by %g%%."
                % (payload.sector, magnitude * 100),
                "All other holdings and cash are unchanged.",
            ],
            "parameters": {"market_shock": 0.0,
                           "sector_shocks": {payload.sector: magnitude},
                           "stock_shocks": {}},
        }
    elif payload.type == "stock":
        if not payload.symbol:
            raise ApiError(422, "validation_error",
                           "symbol is required for a stock scenario")
        symbol = payload.symbol.upper()
        held = {p["symbol"] for p in positions}
        if symbol not in held:
            raise ApiError(
                422, "symbol_not_in_portfolio",
                "symbol %s is not held in this portfolio" % symbol,
            )
        entry = {
            "scenario_id": "stock_custom",
            "name": "%s single-stock shock -%g%%"
                    % (symbol, magnitude * 100),
            "type": "stock",
            "assumptions": [
                "Only %s falls, by %g%%." % (symbol, magnitude * 100),
                "All other holdings and cash are unchanged.",
            ],
            "parameters": {"market_shock": 0.0, "sector_shocks": {},
                           "stock_shocks": {symbol: magnitude}},
        }
    else:
        raise ApiError(
            422, "validation_error",
            "type must be one of: market, sector, stock",
        )
    return _run(session, entry, positions, cash)


@router.post("/combined")
def run_combined(payload: CombinedIn,
                 session: Session = Depends(get_session)):
    """Run a custom combined scenario (multiplicative shocks)."""
    portfolio, report, positions, cash, drawdowns, catalogue = _state(session)

    for sector, value in payload.sector_shocks.items():
        if value < 0 or value > stress.MAX_SHOCK:
            raise ApiError(
                422, "invalid_shock",
                "sector shock for %r must be between 0 and %.2f"
                % (sector, stress.MAX_SHOCK),
            )
    held_sectors = {p["sector"] or stress.UNKNOWN_SECTOR
                    for p in positions}
    for sector in payload.sector_shocks:
        if sector not in held_sectors:
            raise ApiError(
                422, "unknown_sector",
                "sector %r is not present in this portfolio" % sector,
            )
    held = {p["symbol"] for p in positions}
    stock_shocks = {}
    for symbol, value in payload.stock_shocks.items():
        if value < 0 or value > stress.MAX_SHOCK:
            raise ApiError(
                422, "invalid_shock",
                "stock shock for %r must be between 0 and %.2f"
                % (symbol, stress.MAX_SHOCK),
            )
        if symbol.upper() not in held:
            raise ApiError(
                422, "symbol_not_in_portfolio",
                "symbol %s is not held in this portfolio"
                % symbol.upper(),
            )
        stock_shocks[symbol.upper()] = value

    entry = {
        "scenario_id": "combined_custom",
        "name": payload.name or "Custom combined scenario",
        "type": "combined",
        "assumptions": [
            "Shocks combine multiplicatively: each holding's value "
            "is multiplied by (1 - market shock) x (1 - its sector "
            "shock) x (1 - its stock shock).",
            "Cash is not shocked.",
        ],
        "parameters": {
            "market_shock": payload.market_shock,
            "sector_shocks": dict(payload.sector_shocks),
            "stock_shocks": stock_shocks,
        },
    }
    return _run(session, entry, positions, cash)
