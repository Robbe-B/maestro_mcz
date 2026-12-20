"""Read-only firmware information, independent of transport and presentation."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class FirmwareInfo:
    """Keep reported versions and their acquisition time without inferring installation."""

    installed_version: str | None
    latest_version: str | None
    release_summary: str | None
    release_number: int | None
    captured_at: datetime
    no_applicable_update: bool = False

    @property
    def effective_latest_version(self) -> str | None:
        """Represent a confirmed no-candidate result without changing reported metadata."""
        return (
            self.installed_version if self.no_applicable_update else self.latest_version
        )
