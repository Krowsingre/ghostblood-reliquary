"""Stable media-item identity helpers.

A media item's identity is intentionally separate from its current retrieval URL.
Resolvers are allowed to refresh signed, temporary, CDN, or otherwise transient
media URLs without changing which logical media item a queue/history record means.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Mapping
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


TEMPORARY_QUERY_KEYS = frozenset(
    {
        "token",
        "expires",
        "expire",
        "exp",
        "signature",
        "sig",
        "policy",
        "key-pair-id",
        "hdnts",
        "hmac",
        "auth",
        "auth_token",
        "jwt",
    }
)

_IDENTITY_KEYS = frozenset(
    {
        "id",
        "uuid",
        "guid",
        "uid",
        "slug",
        "md5",
        "sha1",
        "sha256",
        "hash",
        "checksum",
        "archive_id",
        "media_id",
        "file_id",
        "audio_id",
        "video_id",
        "image_id",
        "asset_id",
        "attachment_id",
        "post_id",
        "item_id",
    }
)

_MEDIA_CONTAINER_KEYS = frozenset(
    {
        "file",
        "audiofile",
        "audio_file",
        "mediafile",
        "media_file",
        "media",
        "asset",
        "audio",
        "video",
        "image",
        "attachment",
        "resource",
        "download",
    }
)


def _normalized_key(value: object) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(value or "").casefold()).strip("_")


def _identity_field(key: object) -> bool:
    normalized = _normalized_key(key)
    return bool(
        normalized in _IDENTITY_KEYS
        or normalized.endswith("_id")
        or normalized.endswith("_uuid")
        or normalized.endswith("_guid")
    )


def stable_url_identity(url: str) -> str:
    """Normalize a URL for identity while discarding known signing parameters."""

    parts = urlsplit(str(url or "").strip())
    query = urlencode(
        sorted(
            (key, value)
            for key, value in parse_qsl(parts.query, keep_blank_values=True)
            if key.casefold() not in TEMPORARY_QUERY_KEYS
            and not key.casefold().startswith(("x-amz-", "x-goog-"))
        )
    )
    return urlunsplit(
        (parts.scheme.casefold(), parts.netloc.casefold(), parts.path, query, "")
    )


def media_url_key(url: str) -> str:
    """Compatibility fallback identity for a media URL.

    This is deliberately a fallback. A resolver/extractor identity should be used
    when one exists because even the path/host of a refreshed CDN URL may change.
    """

    stable = stable_url_identity(url)
    return hashlib.sha256(stable.encode("utf-8")).hexdigest()


def _scalar_identity(value: Any) -> str:
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, (str, int, float)):
        text = str(value).strip()
        return text if text else ""
    return ""


def stable_metadata_identity(metadata: Mapping[str, Any] | None) -> tuple[tuple[str, str], ...]:
    """Return conservative extractor-provided identifiers for one media item.

    File/media-container identifiers take precedence over broader post/source IDs.
    This prevents collection metadata or unrelated nested IDs (for example tags or
    users) from becoming part of the file identity when a stronger file ID exists.
    """

    if not isinstance(metadata, Mapping):
        return ()

    media_tokens: list[tuple[str, str]] = []
    top_tokens: list[tuple[str, str]] = []
    slug_tokens: list[tuple[str, str]] = []

    for raw_container, value in metadata.items():
        container = _normalized_key(raw_container)
        if not (
            container in _MEDIA_CONTAINER_KEYS
            or container.endswith("_file")
            or container.endswith("file")
            or container.endswith("_media")
            or container.endswith("_asset")
        ):
            continue
        if not isinstance(value, Mapping):
            continue
        for raw_key, nested in value.items():
            if not _identity_field(raw_key):
                continue
            scalar = _scalar_identity(nested)
            if scalar:
                media_tokens.append(
                    (f"{container}.{_normalized_key(raw_key)}", scalar)
                )

    if media_tokens:
        return tuple(sorted(set(media_tokens)))

    for raw_key, value in metadata.items():
        if not _identity_field(raw_key):
            continue
        scalar = _scalar_identity(value)
        if not scalar:
            continue
        normalized = _normalized_key(raw_key)
        target = slug_tokens if normalized == "slug" else top_tokens
        target.append((normalized, scalar))

    if top_tokens:
        return tuple(sorted(set(top_tokens)))
    return tuple(sorted(set(slug_tokens)))


def source_item_key(
    *,
    original_url: str,
    resolver_method: str,
    metadata: Mapping[str, Any] | None = None,
    resolved_url: str = "",
    single_item: bool = False,
    explicit_key: str = "",
) -> str:
    """Build a stable logical item identity independent of a transient media URL.

    Preference order:
      1. an explicit resolver-provided item key;
      2. stable extractor metadata IDs/hashes, namespaced by source;
      3. the canonical original source for one source-owned/handler-backed item;
      4. a normalized direct-media URL as a fail-closed compatibility fallback.
    """

    explicit = str(explicit_key or "").strip()
    if explicit:
        return explicit

    source = stable_url_identity(original_url)
    method = str(resolver_method or "").strip().casefold()
    identity = stable_metadata_identity(metadata)
    if identity:
        payload = {
            "v": 2,
            "method": method,
            "source": source,
            "metadata": identity,
        }
    elif (
        single_item
        and source
        and stable_url_identity(resolved_url or original_url) == source
    ):
        # A handler-backed/source-owned item can use the canonical source itself.
        # A separate direct/CDN URL is not allowed to gain identity merely because
        # the current resolution happened to contain one item.
        payload = {
            "v": 2,
            "method": method,
            "source": source,
            "single_item": True,
        }
    else:
        fallback = stable_url_identity(resolved_url)
        payload = {
            "v": 2,
            "method": method,
            "source": source,
            "resolved_fallback": fallback,
        }

    serialized = json.dumps(
        payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True
    )
    return "v2:" + hashlib.sha256(serialized.encode("utf-8")).hexdigest()
