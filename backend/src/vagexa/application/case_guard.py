"""Closed cases stay readable. New writes are refused."""

from vagexa.adapters.persistence.models import Case
from vagexa.api.errors import Problem


def require_open(case: Case) -> None:
    if case.status != "open":
        raise Problem(
            409,
            "case-closed",
            "Case closed",
            "This case is closed. Existing records stay readable.",
        )
