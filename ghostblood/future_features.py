from __future__ import annotations

from dataclasses import dataclass

from .unlocks import (
    CONVERSION_UNLOCK_BIT,
    SEARCH_UNLOCK_BIT,
    TRANSFER_UNLOCK_BIT,
)


@dataclass(frozen=True, slots=True)
class AppFunction:
    """One unlockable Home function. ``functional`` says whether it is built.

    A function that is not built shows "<label> is not yet available." when
    its mode is chosen. Building one only flips ``functional`` here.
    """

    id: str
    label: str
    unlock_bit: int
    functional: bool = False


FUNCTIONS = (
    AppFunction("convert", "Convert", CONVERSION_UNLOCK_BIT),
    AppFunction("transfer", "Transfer", TRANSFER_UNLOCK_BIT, functional=True),
    AppFunction("search", "Search", SEARCH_UNLOCK_BIT),
)

FUNCTION_BY_ID = {function.id: function for function in FUNCTIONS}
FUNCTION_BY_BIT = {function.unlock_bit: function for function in FUNCTIONS}

# Old names, kept for one release so nothing that still imports them breaks.
FutureFeature = AppFunction
FUTURE_FEATURES = FUNCTIONS
FUTURE_FEATURE_BY_ID = FUNCTION_BY_ID
FUTURE_FEATURE_BY_BIT = FUNCTION_BY_BIT
