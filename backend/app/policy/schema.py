"""Policy schema (Stage 4, roadmap sections 3 and 9).

A policy is the set of hard-rule limits a portfolio's trades are checked
against. All limits are *fractions*, never percentages (roadmap global
rule 8): 0.30 means 30%. VaR and drawdown limits follow the sign
convention of roadmap global rule 7 — they are compared against VaR /
drawdown values reported as positive loss fractions.

Every limit must lie between 0 and 1. ``max_var_95`` and
``max_drawdown`` may be set to None, which *disables* that rule: the
engine then reports it as skipped rather than evaluating it. That is
what the roadmap's pure-arithmetic tests use ("use a policy with VaR
rule disabled for pure arithmetic tests", section 9), and it is also
the honest choice when the history needed for the rule is unavailable
to a caller. The other three limits are always evaluated.

A sector limit below the stock limit is not an error (roadmap section
9: "sector limit >= stock limit is NOT required but warn if not"), so
it produces a warning — see :meth:`Policy.policy_warnings` — never a
validation failure.
"""
import warnings

from pydantic import BaseModel, ConfigDict, Field, field_validator

_LIMIT_FIELDS = (
    "max_stock_exposure",
    "max_sector_exposure",
    "min_cash",
    "max_var_95",
    "max_drawdown",
)


class Policy(BaseModel):
    """Hard-rule limits for one portfolio (roadmap section 3 defaults)."""

    model_config = ConfigDict(extra="forbid")

    max_stock_exposure: float = Field(default=0.30)
    max_sector_exposure: float = Field(default=0.50)
    min_cash: float = Field(default=0.05)
    # Optional: None disables the rule (documented above).
    max_var_95: float | None = Field(default=0.05)
    max_drawdown: float | None = Field(default=0.15)

    @field_validator(*_LIMIT_FIELDS, mode="after")
    @classmethod
    def _limits_are_fractions(cls, value: float | None) -> float | None:
        if value is None:
            return None
        if not 0.0 <= float(value) <= 1.0:
            raise ValueError(
                "policy limits are fractions and must lie between 0 and 1"
            )
        return float(value)

    def policy_warnings(self) -> list[str]:
        """Non-fatal configuration warnings (never validation errors)."""
        out: list[str] = []
        if self.max_sector_exposure < self.max_stock_exposure:
            out.append(
                "max_sector_exposure (%s) is below max_stock_exposure (%s): "
                "a single stock can then breach the sector limit on its own"
                % (self.max_sector_exposure, self.max_stock_exposure)
            )
        return out

    def warn_if_misconfigured(self) -> list[str]:
        """Emit :meth:`policy_warnings` as Python warnings; return them."""
        out = self.policy_warnings()
        for message in out:
            warnings.warn(message, UserWarning, stacklevel=2)
        return out


#: The roadmap section 3 default policy, used by the seed.
DEFAULT_POLICY = Policy()
