from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class DependencyContract:
    """Version contract for one Ghostblood-owned media dependency.

    `minimum_version` is the oldest version this Ghostblood build accepts. An
    empty minimum means the executable only has to pass its normal version
    probe. Profile channels describe which release family Initial Setup should
    use when repair is required; they are not an instruction to update a
    compatible installation on every launch.
    """

    name: str
    kind: str
    minimum_version: str = ""
    preferred_channel: str = ""


@dataclass(frozen=True)
class DependencyCompatibility:
    name: str
    available: bool
    compatible: bool
    detected_version: str
    minimum_version: str
    reason: str = ""

    @property
    def requires_repair(self) -> bool:
        return not self.compatible


# This is the single product/runtime compatibility manifest. Changing a minimum
# here changes Initial Setup, startup health assessment, profile update checks,
# and installer activation validation together.
DEPENDENCY_CONTRACTS: dict[str, DependencyContract] = {
    # Stable 2026.08.19 is the current product baseline. Later nightly/master
    # builds compare correctly because their version begins with the same date
    # tuple and may contain additional numeric components.
    "yt-dlp": DependencyContract(
        name="yt-dlp",
        kind="profile",
        minimum_version="2026.08.19",
        preferred_channel="stable",
    ),
    # 1.32.10 is the minimum gallery-dl extractor line accepted by this build.
    # Compatibility is enforced product-wide rather than inside a site handler.
    "gallery-dl": DependencyContract(
        name="gallery-dl",
        kind="profile",
        minimum_version="1.32.10",
        preferred_channel="stable",
    ),
    # yt-dlp 2026.06.09 raised its supported Deno floor to 2.3.0. Ghostblood
    # owns Deno privately, so an older private copy is a repair condition.
    "deno": DependencyContract(
        name="deno",
        kind="runtime",
        minimum_version="2.3.0",
    ),
    # Ghostblood currently depends on FFmpeg/FFprobe feature probing rather
    # than a specific release number. They still live in this manifest so the
    # same compatibility path owns all five private dependencies.
    "ffmpeg": DependencyContract(name="ffmpeg", kind="runtime"),
    "ffprobe": DependencyContract(name="ffprobe", kind="runtime"),
}


_VERSION_PATTERNS: dict[str, re.Pattern[str]] = {
    "yt-dlp": re.compile(r"(?<!\d)(\d{4}\.\d{1,2}\.\d{1,2}(?:\.\d+)*)"),
    "gallery-dl": re.compile(r"(?<!\d)(\d+\.\d+\.\d+(?:\.\d+)*)"),
    "deno": re.compile(r"(?<!\d)(\d+\.\d+\.\d+(?:\.\d+)*)"),
    "ffmpeg": re.compile(r"(?<!\d)(\d+(?:\.\d+){1,3})"),
    "ffprobe": re.compile(r"(?<!\d)(\d+(?:\.\d+){1,3})"),
}


def dependency_contract(name: str) -> DependencyContract:
    normalized = str(name or "").strip().lower()
    try:
        return DEPENDENCY_CONTRACTS[normalized]
    except KeyError as exc:
        raise ValueError(f"Unknown Ghostblood dependency: {normalized}") from exc


def extract_dependency_version(name: str, raw_version: str) -> str:
    """Extract a comparable numeric version from a tool's version banner."""
    normalized = str(name or "").strip().lower()
    text = str(raw_version or "").strip()
    if not text:
        return ""
    pattern = _VERSION_PATTERNS.get(normalized)
    if pattern is None:
        pattern = re.compile(r"(?<!\d)(\d+(?:\.\d+)+)")
    match = pattern.search(text)
    return match.group(1) if match else ""


def _version_tuple(value: str) -> tuple[int, ...]:
    text = str(value or "").strip()
    if not text:
        return ()
    try:
        return tuple(int(part) for part in text.split("."))
    except ValueError:
        return ()


def version_at_least(detected: str, minimum: str) -> bool:
    detected_parts = _version_tuple(detected)
    minimum_parts = _version_tuple(minimum)
    if not detected_parts or not minimum_parts:
        return False
    width = max(len(detected_parts), len(minimum_parts))
    lhs = detected_parts + (0,) * (width - len(detected_parts))
    rhs = minimum_parts + (0,) * (width - len(minimum_parts))
    return lhs >= rhs


def assess_dependency_version(name: str, raw_version: str) -> DependencyCompatibility:
    contract = dependency_contract(name)
    raw = str(raw_version or "").strip()
    if not raw:
        return DependencyCompatibility(
            name=contract.name,
            available=False,
            compatible=False,
            detected_version="",
            minimum_version=contract.minimum_version,
            reason="executable is missing or failed its version probe",
        )

    detected = extract_dependency_version(contract.name, raw)
    if not contract.minimum_version:
        return DependencyCompatibility(
            name=contract.name,
            available=True,
            compatible=True,
            detected_version=detected or raw,
            minimum_version="",
        )

    if not detected:
        return DependencyCompatibility(
            name=contract.name,
            available=True,
            compatible=False,
            detected_version=raw,
            minimum_version=contract.minimum_version,
            reason="version could not be interpreted",
        )

    compatible = version_at_least(detected, contract.minimum_version)
    reason = "" if compatible else f"requires {contract.minimum_version} or newer"
    return DependencyCompatibility(
        name=contract.name,
        available=True,
        compatible=compatible,
        detected_version=detected,
        minimum_version=contract.minimum_version,
        reason=reason,
    )


def require_compatible_version(name: str, raw_version: str) -> DependencyCompatibility:
    state = assess_dependency_version(name, raw_version)
    if not state.compatible:
        detected = state.detected_version or "unavailable"
        requirement = (
            f"; requires {state.minimum_version} or newer"
            if state.minimum_version
            else ""
        )
        raise RuntimeError(
            f"The {state.name} executable is incompatible (detected {detected}{requirement})."
        )
    return state
