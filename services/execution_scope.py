"""The immutable, complete description of one approved act or bounded batch."""
from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime, UTC
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def payload_hash(payload: Any) -> str:
    """Hash the complete JSON payload. NaN and non-JSON values are rejected."""
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                     allow_nan=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


class ExecutionScope(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    action_type: str = Field(min_length=1, max_length=80)
    resource_type: str = Field(min_length=1, max_length=80)
    resource: str = Field(min_length=1, max_length=256)
    platform: str = Field(min_length=1, max_length=80)
    account_lane_id: str = Field(min_length=1, max_length=256)
    account_id: str = Field(min_length=1, max_length=256)
    target: str = Field(min_length=1, max_length=256)
    payload_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    maximum_uses: int = Field(ge=1, le=100)
    max_cost: float = Field(ge=0, allow_inf_nan=False)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    valid_from: str
    expires_at: str
    trace_id: str = Field(min_length=1, max_length=128)

    @field_validator("action_type", "resource_type", "resource", "platform", "account_lane_id",
                     "account_id", "target", "trace_id")
    @classmethod
    def bounded_identifier(cls, value: str) -> str:
        if value != value.strip() or any(ord(c) < 32 for c in value):
            raise ValueError("scope identifiers must be nonempty and contain no control characters")
        return value

    @field_validator("valid_from", "expires_at")
    @classmethod
    def utc_time(cls, value: str) -> str:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError("authority requires timezone-aware timestamps")
        return parsed.astimezone(UTC).isoformat()

    @model_validator(mode="after")
    def window_order(self):
        if self.start >= self.end:
            raise ValueError("authority window must have positive duration")
        return self

    @property
    def start(self) -> datetime:
        return datetime.fromisoformat(self.valid_from)

    @property
    def end(self) -> datetime:
        return datetime.fromisoformat(self.expires_at)

    @property
    def digest(self) -> str:
        return payload_hash(self.model_dump())


def finite_cost(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (float, int)):
        raise ValueError("cost must be a finite nonnegative number")
    value = float(value)
    if not math.isfinite(value) or value < 0:
        raise ValueError("cost must be a finite nonnegative number")
    return value
