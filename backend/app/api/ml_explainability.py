"""API routes: SHAP explanations of Stage 7 forecasts (Stage 10).

Dedicated additive endpoints (Decision D3): existing Stage 7
response contracts are unchanged, and explanation cost/failure is
isolated from the forecast endpoints. SHAP values explain model
behaviour, not causation, and are never read by the policy engine
or trade evaluation (docs/STAGE10_PLAN.md).

Conventions follow the rest of the API: fractions, not percentages;
errors use ``{"error": {"code", "message"}}``. Unknown symbol 404
``unknown_symbol``; insufficient history 422
``insufficient_history``; invalid horizon 422 ``validation_error``;
fallback model / SHAP unavailable 503 ``explanation_unavailable``.
"""
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.common import ApiError, get_session, get_stock_or_404
from app.ml import explainability as ex_service
from app.ml import volatility as vol_service

router = APIRouter(prefix="/api/ml", tags=["ml-explainability"])


class TrainedOn(BaseModel):
    production_fit_start: str
    production_fit_end: str
    production_fit_rows: int
    dataset_rows: int


class Contribution(BaseModel):
    rank: int
    feature: str
    label: str
    description: str
    feature_value: float
    shap_value: float
    direction: str
    share_of_absolute_contribution: float


class LocalExplanationOut(BaseModel):
    symbol: str
    horizon_days: int
    as_of: str
    model: str
    model_version: str
    explainer: str
    explanation_version: str
    shap_version: str
    data_fingerprint: str
    trained_on: TrainedOn
    base_value: float
    raw_model_output: float
    predicted_volatility: float
    clipping_applied: bool
    additivity_error: float
    contributions: list[Contribution]
    interpretation: str
    disclaimer: str


class GlobalSample(BaseModel):
    kind: str
    start: str
    end: str
    rows: int
    excluded_from_production_training: bool


class GlobalFeature(BaseModel):
    rank: int
    feature: str
    label: str
    description: str
    mean_absolute_shap: float
    mean_signed_shap: float
    median_absolute_shap: float
    std_shap: float
    min_shap: float
    max_shap: float
    positive_share: float
    importance_share: float


class SummaryPoint(BaseModel):
    feature: str
    date: str
    shap_value: float
    feature_value: float
    feature_percentile: float


class GlobalExplanationOut(BaseModel):
    symbol: str
    horizon_days: int
    as_of: str
    model: str
    model_version: str
    explainer: str
    explanation_version: str
    shap_version: str
    data_fingerprint: str
    trained_on: TrainedOn
    sample: GlobalSample
    base_value: float
    mean_raw_model_output: float
    max_additivity_error: float
    features: list[GlobalFeature]
    summary_points: list[SummaryPoint]
    summary_points_sampled_from_rows: int
    interpretation: str
    disclaimer: str


def _validated_horizon(horizon_days: int) -> int:
    if horizon_days not in ex_service.HORIZONS:
        raise ApiError(
            422, "validation_error",
            "horizon_days must be 1 or 5, got %d" % horizon_days,
        )
    return horizon_days


def _explanation_or_error(compute, session: Session, symbol: str,
                          horizon: int) -> dict:
    try:
        return compute(session, symbol, horizon)
    except vol_service.InsufficientHistoryError as exc:
        raise ApiError(422, "insufficient_history", str(exc)) from exc
    except ex_service.ExplanationUnavailableError as exc:
        raise ApiError(503, "explanation_unavailable", str(exc)) from exc
    except ex_service.ExplanationIntegrityError as exc:
        raise ApiError(500, "internal_error", str(exc)) from exc


@router.get(
    "/volatility/{symbol}/explanation",
    response_model=LocalExplanationOut,
)
def local_explanation(
    symbol: str,
    horizon_days: int = Query(1),
    session: Session = Depends(get_session),
):
    """SHAP explanation of the latest forecast for one symbol/horizon.

    All 18 feature contributions, signed, in annualised-volatility
    fraction units. Explains model behaviour, not causation.
    """
    stock = get_stock_or_404(session, symbol)
    horizon = _validated_horizon(horizon_days)
    return _explanation_or_error(
        ex_service.get_local_explanation, session, stock.symbol, horizon
    )


@router.get(
    "/volatility/{symbol}/explanation/global",
    response_model=GlobalExplanationOut,
)
def global_explanation(
    symbol: str,
    horizon_days: int = Query(1),
    session: Session = Depends(get_session),
):
    """Global SHAP importance over the chronological test split."""
    stock = get_stock_or_404(session, symbol)
    horizon = _validated_horizon(horizon_days)
    return _explanation_or_error(
        ex_service.get_global_explanation, session, stock.symbol, horizon
    )
