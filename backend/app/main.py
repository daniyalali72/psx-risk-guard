"""PSX RiskGuard API — FastAPI application entry point.

Stage 1 scope: the app factory and GET /health only. Market, portfolio,
risk, policy and trade routes arrive in Stage 5 (roadmap section 10).

Conventions (roadmap section 1): percentages in the API are fractions
(0.30), not 30; VaR, CVaR and drawdown are reported as positive loss
fractions.
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings


def create_app() -> FastAPI:
    app = FastAPI(title=settings.app_name)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    return app


app = create_app()
