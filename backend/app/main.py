"""PSX RiskGuard API — FastAPI application entry point.

Stage 1 scope was the app factory and GET /health. Stage 5 (roadmap
section 10) wires the market, portfolio, risk, policies and trades
routers, and registers the handlers for the one consistent error
format (documented in :mod:`app.api.common` and the README):

    {"error": {"code": <str>, "message": <str>}}

Validation errors add a ``details`` list inside the ``error`` object.
The ML volatility endpoints arrived in Stage 7 and the ML anomaly
endpoints in Stage 8 (both additive; neither influences trade
decisions). The stress-testing endpoints arrived in Stage 9
(``/api/stress/...``): a deterministic, read-only scenario engine —
also additive, and its results never influence trade decisions.
Stage 10 added SHAP explanation endpoints for the Stage 7 forecasts
(``/api/ml/volatility/{symbol}/explanation[/global]``): additive,
read-only, explaining model behaviour only — never trade decisions.

Conventions (roadmap section 1): percentages in the API are fractions
(0.30), not 30; VaR, CVaR and drawdown are reported as positive loss
fractions. Authentication is skipped for the MVP (single demo user;
roadmap section 10).
"""
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.orm import sessionmaker
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api import (
    market,
    ml,
    ml_anomalies,
    ml_explainability,
    policies,
    portfolio,
    risk,
    stress_testing,
    trades,
)
from app.api.common import ApiError
from app.config import settings
from app.db.session import SessionLocal, engine as default_engine


def _error_response(status_code: int, code: str, message: str,
                    details=None) -> JSONResponse:
    error = {"code": code, "message": message}
    if details is not None:
        error["details"] = details
    return JSONResponse(status_code=status_code, content={"error": error})


def create_app(db_engine=None) -> FastAPI:
    """Build the app.

    ``db_engine`` optionally binds the API to a different SQLAlchemy
    engine (tests bind a temporary database); by default the
    configured database from :mod:`app.db.session` is used.
    """
    app = FastAPI(title=settings.app_name)
    app.state.engine = db_engine if db_engine is not None else default_engine
    app.state.session_factory = (
        sessionmaker(autocommit=False, autoflush=False, bind=app.state.engine)
        if db_engine is not None
        else SessionLocal
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(ApiError)
    async def _api_error_handler(request: Request, exc: ApiError):
        return _error_response(exc.status_code, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def _validation_handler(request: Request, exc: RequestValidationError):
        details = [
            {
                "field": ".".join(str(p) for p in err["loc"]),
                "message": err["msg"],
                "type": err["type"],
            }
            for err in exc.errors()
        ]
        return _error_response(
            422, "validation_error", "request validation failed",
            details=details,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_handler(request: Request, exc: StarletteHTTPException):
        code = "not_found" if exc.status_code == 404 else "http_error"
        return _error_response(exc.status_code, code, str(exc.detail))

    @app.exception_handler(ValueError)
    async def _value_error_handler(request: Request, exc: ValueError):
        return _error_response(400, "bad_request", str(exc))

    @app.exception_handler(Exception)
    async def _unhandled_handler(request: Request, exc: Exception):
        return _error_response(
            500, "internal_error", "an internal error occurred"
        )

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    app.include_router(market.router)
    app.include_router(ml.router)
    app.include_router(ml_anomalies.router)
    app.include_router(ml_explainability.router)
    app.include_router(portfolio.router)
    app.include_router(risk.router)
    app.include_router(policies.router)
    app.include_router(trades.router)
    app.include_router(stress_testing.router)

    return app


app = create_app()
