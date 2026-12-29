"""Context-local dice barrier for deterministic GM packet validation.

No sampled face or stochastic rounding value is substituted. The boundary
signals that further state-dependent validation needs actual reserved dice.
"""
from contextvars import ContextVar

VALIDATING = ContextVar("economy_validating_without_dice", default=False)


class DiceRequired(Exception):
    """Internal control flow: actual outcome-dependent work starts here."""


def require_execution():
    if VALIDATING.get():
        raise DiceRequired()
