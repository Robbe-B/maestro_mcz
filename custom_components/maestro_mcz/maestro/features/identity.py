"""Physical stove identity without transport addresses or Home Assistant types."""

from dataclasses import dataclass


@dataclass(frozen=True)
class StoveIdentity:
    """Keep physical identity stable while diagnostic metadata becomes available."""

    unique_code: str
    name: str
    model_name: str | None
    serial_number: str | None = None
    software_version: str | None = None
