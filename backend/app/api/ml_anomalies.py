"""API routes: ML anomaly detection (Stage 8).

These endpoints are **additive**: they were deliberately absent in
Tier 1 (not stubbed) and are implemented now, in Stage 8, in their
own router file so the Stage 7 router (``app.api.ml``) stays
untouched. Anomaly flags are a statistical screen over historical
data for information only — they are not read by the policy engine
and never influence a trade decision (docs/STAGE8_PLAN.md §9).

Conventions follow the rest of the API: values are fractions, not
percentages, and errors use the one consistent shape
``{"error": {"code", "message"}}`` (see :mod:`app.api.common`).
Anomaly scores are relative outlier rankings, **not probabilities**
— every payload carries the ``score_note`` saying so. A symbol with
too little scorable history returns 422 ``insufficient_history``
instead of a fabricated result.
"""
import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.common import ApiError, get_session, get_stock_or_404
from app.db.models import Stock
from app.ml import anomaly as anomaly_service

router = APIRouter(prefix="/api/ml", tags=["ml"])


class AnomalyContext(BaseModel):
    gap_days: int
    close: float


class AnomalyItem(BaseModel):
    symbol: str
    date: str
    anomaly_score: float
    score_percentile: float
    severity: str
    category: str
    features: dict[str, float]
    context: AnomalyContext
    explanation: str


class ModelParameters(BaseModel):
    contamination: float
    n_estimators: int
    random_state: int
    features: list[str]


class TrainedOn(BaseModel):
    start: str
    end: str
    observations: int
    scorable_observations: int


class SymbolAnomalySummary(BaseModel):
    total_anomalies: int
    by_severity: dict[str, int]
    by_category: dict[str, int]
    first_anomaly_date: str | None
    last_anomaly_date: str | None


class AnomaliesForSymbolOut(BaseModel):
    symbol: str
    as_of: str
    model_version: str
    model: str
    parameters: ModelParameters
    trained_on: TrainedOn
    summary: SymbolAnomalySummary
    anomalies: list[AnomalyItem]
    score_note: str
    disclaimer: str


class LastAnomaly(BaseModel):
    date: str
    anomaly_score: float
    severity: str
    category: str


class SummarySymbolItem(BaseModel):
    symbol: str
    total_anomalies: int
    by_severity: dict[str, int]
    by_category: dict[str, int]
    last_anomaly: LastAnomaly | None


class SummaryTotals(BaseModel):
    anomalies: int
    by_severity: dict[str, int]
    by_category: dict[str, int]


class YearCount(BaseModel):
    year: int
    anomalies: int


class AnomalySummaryOut(BaseModel):
    symbols: list[SummarySymbolItem]
    totals: SummaryTotals
    by_year: list[YearCount]
    recent_anomalies: list[AnomalyItem]
    model_version: str
    score_note: str
    disclaimer: str


def _anomalies_or_error(session: Session, symbol: str) -> dict:
    try:
        return anomaly_service.get_anomalies(session, symbol)
    except anomaly_service.InsufficientHistoryError as exc:
        raise ApiError(422, "insufficient_history", str(exc)) from exc


@router.get("/anomalies", response_model=AnomalySummaryOut)
def all_anomalies(
    recent_limit: int = Query(10, ge=1, le=50),
    session: Session = Depends(get_session),
):
    """Anomaly summary across every symbol in the universe.

    Symbols whose history is too short are omitted from the summary
    (their per-symbol endpoint explains why with a 422); with the
    real 15-symbol data set every symbol qualifies.
    """
    symbols = session.execute(
        select(Stock.symbol).order_by(Stock.symbol)
    ).scalars().all()
    items = []
    all_records = []
    totals = {
        "anomalies": 0,
        "by_severity": {"HIGH": 0, "MEDIUM": 0, "LOW": 0},
        "by_category": {c: 0 for c in anomaly_service.CATEGORIES},
    }
    year_counts: dict[int, int] = {}
    for symbol in symbols:
        try:
            result = anomaly_service.get_anomalies(session, symbol)
        except anomaly_service.InsufficientHistoryError:
            continue
        summary = result["summary"]
        records = result["anomalies"]
        all_records.extend(records)
        totals["anomalies"] += summary["total_anomalies"]
        for key, value in summary["by_severity"].items():
            totals["by_severity"][key] += value
        for key, value in summary["by_category"].items():
            totals["by_category"][key] += value
        for record in records:
            year = int(record["date"][:4])
            year_counts[year] = year_counts.get(year, 0) + 1
        last = records[0] if records else None
        items.append(SummarySymbolItem(
            symbol=symbol,
            total_anomalies=summary["total_anomalies"],
            by_severity=summary["by_severity"],
            by_category=summary["by_category"],
            last_anomaly=LastAnomaly(
                date=last["date"],
                anomaly_score=last["anomaly_score"],
                severity=last["severity"],
                category=last["category"],
            ) if last else None,
        ))
    recent = sorted(
        all_records, key=lambda r: r["date"], reverse=True
    )[:recent_limit]
    return AnomalySummaryOut(
        symbols=items,
        totals=SummaryTotals(**totals),
        by_year=[
            YearCount(year=year, anomalies=year_counts[year])
            for year in sorted(year_counts)
        ],
        recent_anomalies=[AnomalyItem(**r) for r in recent],
        model_version=anomaly_service.MODEL_VERSION,
        score_note=anomaly_service.SCORE_NOTE,
        disclaimer=anomaly_service.DISCLAIMER,
    )


@router.get("/anomalies/{symbol}", response_model=AnomaliesForSymbolOut)
def anomalies_for_symbol(
    symbol: str,
    limit: int = Query(20, ge=1, le=200),
    start: datetime.date | None = None,
    end: datetime.date | None = None,
    severity: Literal["LOW", "MEDIUM", "HIGH"] | None = None,
    session: Session = Depends(get_session),
):
    """Anomaly scan for one symbol (Stage 8).

    404 ``unknown_symbol`` for a symbol outside the universe; 422
    ``insufficient_history`` when the stored history has too few
    scorable rows. ``summary`` always describes the symbol's full
    scored history; ``limit``/``start``/``end``/``severity`` filter
    only the ``anomalies`` list (most recent first).
    """
    stock = get_stock_or_404(session, symbol)
    result = _anomalies_or_error(session, stock.symbol)
    records = result["anomalies"]
    if start is not None:
        records = [r for r in records if r["date"] >= start.isoformat()]
    if end is not None:
        records = [r for r in records if r["date"] <= end.isoformat()]
    if severity is not None:
        records = [r for r in records if r["severity"] == severity]
    records = records[:limit]
    return AnomaliesForSymbolOut(
        symbol=result["symbol"],
        as_of=result["as_of"],
        model_version=result["model_version"],
        model=result["model"],
        parameters=ModelParameters(**result["parameters"]),
        trained_on=TrainedOn(**result["trained_on"]),
        summary=SymbolAnomalySummary(**result["summary"]),
        anomalies=[AnomalyItem(**r) for r in records],
        score_note=result["score_note"],
        disclaimer=result["disclaimer"],
    )
