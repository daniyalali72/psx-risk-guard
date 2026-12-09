"""API routes: ML volatility forecasts (Stage 7).

These endpoints are **additive**: they were deliberately absent in
Tier 1 (not stubbed) and are implemented now, in Stage 7. Forecasts
are statistical estimates served for information only — they are not
read by the policy engine and never influence a trade decision
(docs/STAGE7_PLAN.md §8).

Conventions follow the rest of the API: volatilities are fractions,
not percentages, and errors use the one consistent shape
``{"error": {"code", "message"}}`` (see :mod:`app.api.common`).
A symbol with too little usable history returns 422
``insufficient_history`` instead of a fabricated forecast.
"""
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.common import ApiError, get_session, get_stock_or_404
from app.db.models import Stock
from app.ml import volatility as vol_service

router = APIRouter(prefix="/api/ml", tags=["ml"])


class HorizonForecast(BaseModel):
    horizon_days: int
    predicted_volatility: float
    baseline_volatility: float
    risk_classification: str


class MetricPair(BaseModel):
    mae: float
    rmse: float


class ModelVsBaseline(BaseModel):
    model: MetricPair
    baseline: MetricPair


class SplitPart(BaseModel):
    start: str
    end: str
    rows: int


class HorizonEvaluation(BaseModel):
    validation: ModelVsBaseline
    test: ModelVsBaseline
    model_beats_baseline_test: bool
    split: dict[str, SplitPart]


class TrainedOn(BaseModel):
    start: str
    end: str
    observations: int
    usable_observations: int


class RiskBands(BaseModel):
    low_below: float
    high_above: float
    note: str


class VolatilityForecastOut(BaseModel):
    symbol: str
    historical_volatility: float
    historical_risk_classification: str
    as_of: str
    forecasts: list[HorizonForecast]
    model_version: str
    model: str
    trained_on: TrainedOn
    evaluation: dict[str, HorizonEvaluation]
    risk_bands: RiskBands
    disclaimer: str


class VolatilitySummaryItem(BaseModel):
    symbol: str
    as_of: str
    historical_volatility: float
    predicted_volatility_1d: float
    predicted_volatility_5d: float
    risk_classification: str
    model_version: str


class VolatilitySummaryOut(BaseModel):
    symbols: list[VolatilitySummaryItem]
    model_version: str
    disclaimer: str


def _forecast_or_error(session: Session, symbol: str) -> dict:
    try:
        return vol_service.get_forecast(session, symbol)
    except vol_service.InsufficientHistoryError as exc:
        raise ApiError(422, "insufficient_history", str(exc)) from exc


@router.get("/volatility", response_model=VolatilitySummaryOut)
def all_volatility_forecasts(session: Session = Depends(get_session)):
    """Forecast summary for every symbol in the universe.

    Symbols whose history is too short are omitted from the summary
    (their per-symbol endpoint explains why with a 422); with the
    real 15-symbol data set every symbol qualifies.
    """
    symbols = session.execute(
        select(Stock.symbol).order_by(Stock.symbol)
    ).scalars().all()
    items = []
    model_version = None
    for symbol in symbols:
        try:
            result = vol_service.get_forecast(session, symbol)
        except vol_service.InsufficientHistoryError:
            continue
        model_version = result["model_version"]
        by_horizon = {f["horizon_days"]: f for f in result["forecasts"]}
        items.append(VolatilitySummaryItem(
            symbol=symbol,
            as_of=result["as_of"],
            historical_volatility=result["historical_volatility"],
            predicted_volatility_1d=by_horizon[1]["predicted_volatility"],
            predicted_volatility_5d=by_horizon[5]["predicted_volatility"],
            risk_classification=by_horizon[1]["risk_classification"],
            model_version=result["model_version"],
        ))
    return VolatilitySummaryOut(
        symbols=items,
        model_version=model_version or "unavailable",
        disclaimer=vol_service.DISCLAIMER,
    )


@router.get("/volatility/{symbol}", response_model=VolatilityForecastOut)
def volatility_forecast(symbol: str, session: Session = Depends(get_session)):
    """Full volatility forecast for one symbol (Stage 7).

    404 ``unknown_symbol`` for a symbol outside the universe; 422
    ``insufficient_history`` when the stored history is too short to
    train on honestly.
    """
    stock = get_stock_or_404(session, symbol)
    return _forecast_or_error(session, stock.symbol)
