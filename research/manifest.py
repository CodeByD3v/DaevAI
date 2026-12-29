"""Canonical JSON bytes and versioned decoding for research records."""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING, TypeVar

from pydantic import ValidationError

if TYPE_CHECKING:
    from research.contracts import Contract

T = TypeVar("T", bound="Contract")
_CANONICAL_ENCODER = json.JSONEncoder(sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def canonical_json(value: object) -> bytes:
    return _CANONICAL_ENCODER.encode(value).encode("utf-8")


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def decode(contract: type[T], raw: bytes) -> T:
    """Canonical round trip also rejects duplicate keys and alternative encodings."""
    from research.contracts import ResearchError

    if len(raw) > contract.byte_limit:
        raise ResearchError("contract_size_limit")
    try:
        value = contract.model_validate_json(raw)
        if raw == value.canonical_bytes:
            return value
    except (ValueError, UnicodeError, ValidationError):
        pass
    raise ResearchError("invalid_contract")
