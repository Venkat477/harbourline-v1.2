"""Fixture identity loading and access-control validation."""

import hmac
import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path


class IdentityUnavailable(RuntimeError):
    """The fixture identity map is missing, malformed, or unreadable."""

    def __init__(self) -> None:
        super().__init__("Identity mapping is unavailable.")


@dataclass(frozen=True, repr=False)
class IdentityMap:
    groups: frozenset[str]
    _token_groups: tuple[tuple[str, tuple[str, ...]], ...] = field(repr=False)

    def __repr__(self) -> str:
        return "IdentityMap(<redacted>)"


def default_identity_path() -> Path:
    """Return the repository fixture map without reading it at app startup."""
    return Path(__file__).resolve().parents[2] / "identities.json"


def load_identity_map(path: Path | None = None) -> IdentityMap:
    """Load and strictly validate fixture groups and token mappings."""
    identity_path = path if path is not None else default_identity_path()
    try:
        body = json.loads(
            identity_path.read_text(encoding="utf-8"),
            object_pairs_hook=_unique_object,
        )
    except OSError, UnicodeError, json.JSONDecodeError, RecursionError, ValueError:
        raise IdentityUnavailable() from None

    if type(body) is not dict or set(body) != {"groups", "tokens"}:
        raise IdentityUnavailable()
    raw_groups = body["groups"]
    raw_tokens = body["tokens"]
    if type(raw_groups) is not list or type(raw_tokens) is not dict:
        raise IdentityUnavailable()
    if any(type(group) is not str or not group or group.strip() != group for group in raw_groups):
        raise IdentityUnavailable()
    groups = frozenset(raw_groups)
    if len(groups) != len(raw_groups) or "public" not in groups or not groups:
        raise IdentityUnavailable()
    if not raw_tokens:
        raise IdentityUnavailable()

    token_groups: list[tuple[str, tuple[str, ...]]] = []
    for token, raw_mapping in raw_tokens.items():
        if (
            type(token) is not str
            or not token
            or not token.isascii()
            or any(ord(character) < 0x21 or ord(character) == 0x7F for character in token)
            or type(raw_mapping) is not list
        ):
            raise IdentityUnavailable()
        if any(type(group) is not str or group not in groups for group in raw_mapping):
            raise IdentityUnavailable()
        if len(set(raw_mapping)) != len(raw_mapping):
            raise IdentityUnavailable()
        token_groups.append((token, tuple(sorted(raw_mapping))))

    return IdentityMap(groups=groups, _token_groups=tuple(token_groups))


def validate_document_groups(identity_map: IdentityMap, groups: object) -> tuple[str, ...]:
    """Validate manifest ACL groups against the known fixture group set."""
    if type(groups) is not list or not groups:
        raise ValueError("invalid_groups")
    if any(type(group) is not str or group not in identity_map.groups for group in groups):
        raise ValueError("invalid_groups")
    if len(set(groups)) != len(groups):
        raise ValueError("invalid_groups")
    return tuple(sorted(groups))


def resolve_bearer(
    authorization_headers: Sequence[str], identity_map: IdentityMap
) -> tuple[str, ...] | None:
    """Resolve exactly one known bearer header using constant-time token comparisons."""
    if len(authorization_headers) != 1:
        return None
    parts = authorization_headers[0].split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    try:
        provided = parts[1].encode("utf-8")
    except UnicodeError:
        return None

    matched_groups: tuple[str, ...] | None = None
    for token, groups in identity_map._token_groups:
        if hmac.compare_digest(provided, token.encode("ascii")):
            matched_groups = groups
    return matched_groups


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate identity key")
        result[key] = value
    return result
