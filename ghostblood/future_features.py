from __future__ import annotations

from dataclasses import dataclass

from .unlocks import (
    CONVERSION_UNLOCK_BIT,
    SEARCH_UNLOCK_BIT,
    TRANSFER_UNLOCK_BIT,
)


@dataclass(frozen=True, slots=True)
class FutureFeature:
    """Stable contract for a feature that is intentionally not implemented yet."""

    id: str
    label: str
    unlock_bit: int
    functional: bool = False


FUTURE_FEATURES = (
    FutureFeature("convert", "Convert", CONVERSION_UNLOCK_BIT),
    FutureFeature("transfer", "Transfer", TRANSFER_UNLOCK_BIT),
    FutureFeature("search", "Search", SEARCH_UNLOCK_BIT),
)

FUTURE_FEATURE_BY_ID = {feature.id: feature for feature in FUTURE_FEATURES}
FUTURE_FEATURE_BY_BIT = {feature.unlock_bit: feature for feature in FUTURE_FEATURES}
