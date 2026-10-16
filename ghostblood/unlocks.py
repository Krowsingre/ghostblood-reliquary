"""Persistent hidden-feature authorization bits.

The submitted secret phrases are never stored here. Password matching remains
one-way in ``window.py``; this module only names the resulting feature bits.
"""

MUSIC_UNLOCK_BIT = 1 << 0
CONVERSION_UNLOCK_BIT = 1 << 1
PREVIEW_UNLOCK_BIT = 1 << 2
SEARCH_UNLOCK_BIT = 1 << 3
TRANSFER_UNLOCK_BIT = 1 << 4
COOLDOWN_UNLOCK_BIT = 1 << 5

ALL_UNLOCK_BITS = (
    MUSIC_UNLOCK_BIT
    | CONVERSION_UNLOCK_BIT
    | PREVIEW_UNLOCK_BIT
    | SEARCH_UNLOCK_BIT
    | TRANSFER_UNLOCK_BIT
    | COOLDOWN_UNLOCK_BIT
)

