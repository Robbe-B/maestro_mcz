"""Validate the read-only firmware lists and release metadata."""

from dataclasses import dataclass
from typing import Self

from ..response_types import require_json_object


def _text(value: object, position: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"{position} must be text or null")
    return value if value.strip() else None


@dataclass(frozen=True)
class FirmwareVersion:
    """One explicitly named component; a missing version remains unknown."""

    group: str | None
    version: str | None
    firmware_name: str | None


def parse_firmware_versions(value: object) -> tuple[FirmwareVersion, ...]:
    """Reject malformed lists and duplicate component identities without exporting payloads."""
    if not isinstance(value, list):
        raise TypeError("Firmware response must be a list")
    result = []
    groups: set[str] = set()
    for index, item in enumerate(value):
        data = require_json_object(item)
        group = _text(data.get("Group"), f"Firmware[{index}].Group")
        if group in ("board", "panel"):
            if group in groups:
                raise ValueError(f"Firmware[{index}].Group is duplicated")
            groups.add(group)
        result.append(
            FirmwareVersion(
                group,
                _text(data.get("Version"), f"Firmware[{index}].Version"),
                _text(data.get("FirmwareName"), f"Firmware[{index}].FirmwareName"),
            )
        )
    return tuple(result)


@dataclass(frozen=True)
class FirmwareDetail:
    """Release is an integer identifier, not a date or version-ordering rule."""

    version: str | None
    release: int | None
    description_key: str | None

    @classmethod
    def parse(cls, value: object) -> Self:
        data = require_json_object(value)
        release = data.get("Release")
        if release is not None and type(release) is not int:
            raise TypeError("Firmware.Release must be an integer or null")
        return cls(
            _text(data.get("Version"), "Firmware.Version"),
            release,
            _text(data.get("UserDescription"), "Firmware.UserDescription"),
        )


def parse_firmware_labels(value: object) -> dict[str, str]:
    """Only translated text is a release summary; unknown keys are not prose."""
    data = require_json_object(value)
    result: dict[str, str] = {}
    for key, label in data.items():
        if not isinstance(key, str) or not isinstance(label, str):
            raise TypeError("Firmware translations must map text keys to text")
        result[key] = label
    return result
