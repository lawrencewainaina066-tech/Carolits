"""Shared result type for watch imports and syncs."""

from __future__ import annotations

from dataclasses import dataclass, field

import db


@dataclass
class SyncResult:
    provider: str
    days_updated: int = 0
    rows_seen: int = 0
    warnings: list[str] = field(default_factory=list)
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None

    @property
    def summary(self) -> str:
        if self.error:
            return self.error
        if self.days_updated == 0:
            return "Connected, but no new readings were found."
        days = "day" if self.days_updated == 1 else "days"
        return f"Updated {self.days_updated} {days} from {self.provider}."

    def record(self, detail: str = "") -> "SyncResult":
        """Write an audit row for this sync."""
        db.record_sync(self.provider, self.days_updated, detail or self.summary)
        return self
