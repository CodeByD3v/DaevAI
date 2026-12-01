"""
Per-service health/readiness check types and aggregation, consumed by
the lifecycle runtime and (later) the dashboard/alerting.
See docs/ARCHITECTURE.md §2.2.
"""

from __future__ import annotations

from pydantic import BaseModel, Field, JsonValue


class HealthStatus(BaseModel):
    """Result of a single service's health() call."""
    name: str
    healthy: bool
    detail: str = ""
    diagnostics: dict[str, JsonValue] = Field(default_factory=dict)


class SystemHealth(BaseModel):
    """Aggregate health across every service the runtime manages."""
    statuses: tuple[HealthStatus, ...]

    @property
    def healthy(self) -> bool:
        return all(s.healthy for s in self.statuses)

    @property
    def unhealthy_services(self) -> tuple[str, ...]:
        return tuple(s.name for s in self.statuses if not s.healthy)

    def summary(self) -> str:
        if self.healthy:
            return f"OK ({len(self.statuses)} services)"
        return f"UNHEALTHY: {', '.join(self.unhealthy_services)}"
