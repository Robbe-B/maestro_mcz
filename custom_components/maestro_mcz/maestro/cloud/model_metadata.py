"""Validate persisted Cloud model metadata without restoring live responses."""

from dataclasses import dataclass
from datetime import datetime
from math import isfinite
from typing import cast

from ..features.identity import StoveIdentity
from .response_types import JsonObject
from .responses.model import Model


class SavedModelError(ValueError):
    """The requested stove has no trustworthy, correctly associated saved model."""


@dataclass(frozen=True)
class SavedModelRequest:
    """The independently confirmed association required to load one saved model."""

    identity: StoveIdentity
    model_id: str
    sensor_set_type_id: str


@dataclass(frozen=True)
class SavedModelDefinition:
    """Complete model metadata and its original confirmed association and age."""

    request: SavedModelRequest
    fetched_at: datetime
    model: Model


def _object(value: object, fields: set[str], context: str) -> dict[str, object]:
    if not isinstance(value, dict) or set(value) != fields:
        raise SavedModelError(f"Invalid fields in saved {context}")
    return cast(dict[str, object], value)


def _text(value: object, context: str, *, nullable: bool = True) -> str | None:
    if value is None and nullable:
        return None
    if not isinstance(value, str) or not value.strip():
        raise SavedModelError(f"Invalid saved {context}")
    return value


def _boolean(value: object, context: str) -> bool | None:
    if value is not None and type(value) is not bool:
        raise SavedModelError(f"Invalid saved {context}")
    return value


def _strings(value: object, context: str) -> list[str] | None:
    if value is None:
        return None
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise SavedModelError(f"Invalid saved {context}")
    return cast(list[str], value).copy()


def _control(value: object) -> JsonObject:
    data = _object(
        value,
        {
            "sensor_name",
            "type",
            "visible",
            "variants",
            "sensor_id",
            "enabled",
            "min",
            "max",
            "mappings",
        },
        "control",
    )
    mappings = data["mappings"]
    if mappings is not None and (
        not isinstance(mappings, dict)
        or any(
            not isinstance(key, str) or type(item) not in (int, str)
            for key, item in mappings.items()
        )
    ):
        raise SavedModelError("Invalid saved control mappings")
    minimum = _text(data["min"], "minimum")
    maximum = _text(data["max"], "maximum")
    kind = _text(data["type"], "control type")
    if kind in {"int", "double"}:
        try:
            bounds = [float(bound) for bound in (minimum, maximum) if bound is not None]
        except (ValueError, OverflowError) as error:
            raise SavedModelError("Invalid saved numeric bounds") from error
        if any(not isfinite(bound) for bound in bounds) or (
            len(bounds) == 2 and bounds[0] > bounds[1]
        ):
            raise SavedModelError("Invalid saved numeric bounds")
    return {
        "SensorName": _text(data["sensor_name"], "sensor name"),
        "Type": kind,
        "Visible": _boolean(data["visible"], "control visibility"),
        "Variants": _strings(data["variants"], "control variants"),
        "SensorId": _text(data["sensor_id"], "sensor ID"),
        "Enabled": _boolean(data["enabled"], "control permission"),
        "Min": minimum,
        "Max": maximum,
        "Mappings": mappings.copy() if isinstance(mappings, dict) else None,
    }


def _group(value: object) -> JsonObject:
    data = _object(
        value,
        {
            "timed",
            "configuration_name",
            "configurations",
            "configuration_id",
            "limitations",
        },
        "command group",
    )
    controls = data["configurations"]
    if not isinstance(controls, list):
        raise SavedModelError("Saved command group requires a control list")
    limitations = data["limitations"]
    if limitations is not None and not isinstance(limitations, str):
        raise SavedModelError("Invalid saved group limitations")
    return {
        "Timed": _boolean(data["timed"], "group timing"),
        "ConfigurationName": _text(data["configuration_name"], "group name"),
        "Configurations": [_control(control) for control in controls],
        "ConfigurationId": _text(data["configuration_id"], "group ID"),
        "Limitations": limitations,
    }


def parse_saved_model(data: object, request: SavedModelRequest) -> SavedModelDefinition:
    """Validate every persisted field before using the ordinary model constructor."""
    snapshot = _object(
        data,
        {"unique_code", "model_id", "sensor_set_type_id", "fetched_at", "model"},
        "model snapshot",
    )
    expected = {
        "unique_code": request.identity.unique_code,
        "model_id": request.model_id,
        "sensor_set_type_id": request.sensor_set_type_id,
    }
    for field, value in expected.items():
        _text(value, field, nullable=False)
        if snapshot[field] != value:
            raise SavedModelError(
                f"Saved model {field} does not match the requested stove"
            )
    timestamp = _text(snapshot["fetched_at"], "fetch timestamp", nullable=False)
    assert timestamp is not None
    try:
        fetched_at = datetime.fromisoformat(timestamp)
    except ValueError as error:
        raise SavedModelError("Invalid saved model fetch timestamp") from error
    if fetched_at.utcoffset() is None:
        raise SavedModelError("Saved model fetch timestamp must include a timezone")
    model = _object(
        snapshot["model"],
        {
            "model_configurations",
            "model_name",
            "model_id",
            "sensor_set_type_id",
            "sensor_ids",
            "properties",
        },
        "model",
    )
    for field in ("model_id", "sensor_set_type_id"):
        if model[field] != expected[field]:
            raise SavedModelError(f"Saved model contains a conflicting {field}")
    groups = model["model_configurations"]
    if not isinstance(groups, list):
        raise SavedModelError("Saved model requires a command-group list")
    parsed = Model(
        {
            "ModelConfigurations": [_group(group) for group in groups],
            "ModelName": _text(model["model_name"], "model name"),
            "ModelId": expected["model_id"],
            "SensorSetTypeId": expected["sensor_set_type_id"],
            "SensorIds": _strings(model["sensor_ids"], "sensor IDs"),
            "Properties": _strings(model["properties"], "model properties"),
        }
    )
    return SavedModelDefinition(request, fetched_at, parsed)
