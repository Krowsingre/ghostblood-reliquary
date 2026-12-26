from __future__ import annotations


# Settings > General > Accelerate Compatible Downloads. Each level is the
# number of parallel fragments passed to yt-dlp as ``--concurrent-fragments``;
# Off passes nothing.
ACCELERATION_LEVELS = {
    "Off": 1,
    "Balanced": 4,
    "Fast": 8,
    "Maximum": 16,
}
ACCELERATION_CHOICES = tuple(ACCELERATION_LEVELS)
DEFAULT_ACCELERATION_LEVEL = "Balanced"


def acceleration_connections(level: object) -> int:
    return ACCELERATION_LEVELS.get(str(level or ""), ACCELERATION_LEVELS[DEFAULT_ACCELERATION_LEVEL])
