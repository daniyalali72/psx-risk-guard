"""API routes: policies (Stage 5, roadmap section 10).

Policies are versioned (roadmap section 3): POST never edits a stored
version — it validates the payload with the Stage 4 ``Policy`` schema
and inserts the next version via the Stage 4 versioning helpers. All
limits are fractions between 0 and 1 (global rule 8); ``max_var_95``
and ``max_drawdown`` may be null, which disables that rule.
"""
import json

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.common import get_demo_portfolio, get_session
from app.policy.decisions import (
    create_policy,
    get_latest_policy,
    get_policy_history,
)
from app.policy.schema import Policy

router = APIRouter(prefix="/api/policies", tags=["policies"])


class PolicyVersionOut(BaseModel):
    version: int
    policy: Policy
    created_at: str


class PoliciesOut(BaseModel):
    portfolio_id: int
    current: PolicyVersionOut | None
    history: list[PolicyVersionOut]


class PolicyPostOut(BaseModel):
    portfolio_id: int
    version: int
    policy: Policy
    warnings: list[str]


def _version_out(row) -> PolicyVersionOut:
    return PolicyVersionOut(
        version=row.version,
        policy=Policy(**json.loads(row.json)),
        created_at=row.created_at.isoformat()
        if hasattr(row.created_at, "isoformat") else str(row.created_at),
    )


@router.get("", response_model=PoliciesOut)
def get_policies(session: Session = Depends(get_session)):
    """Current policy and full version history for the portfolio."""
    portfolio = get_demo_portfolio(session)
    history = get_policy_history(session, portfolio.id)
    current = get_latest_policy(session, portfolio.id)
    return PoliciesOut(
        portfolio_id=portfolio.id,
        current=_version_out(current) if current is not None else None,
        history=[_version_out(row) for row in history],
    )


@router.post("", response_model=PolicyPostOut, status_code=201)
def post_policy(payload: Policy, session: Session = Depends(get_session)):
    """Create a policy version (an update is a new version)."""
    portfolio = get_demo_portfolio(session)
    row = create_policy(session, portfolio.id, payload)
    session.commit()
    return PolicyPostOut(
        portfolio_id=portfolio.id,
        version=row.version,
        policy=payload,
        warnings=payload.policy_warnings(),
    )
