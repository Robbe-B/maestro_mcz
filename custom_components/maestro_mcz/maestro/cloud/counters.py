"""Read lifetime counters independently of live stove communication."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from .binding_types import CloudCounterBinding
from .model_value_reader import get_counter_value
from .responses.counters import Counters

if TYPE_CHECKING:
    from .stove import CloudStove


class CloudCounterReading:
    """Keep raw statistic units and cache access out of Home Assistant sensors."""

    def __init__(
        self,
        stove: CloudStove,
        binding: CloudCounterBinding,
        values: Callable[[], Counters | None],
    ) -> None:
        self._stove = stove
        self._binding = binding
        self._values = values
        self.definition = binding.feature

    @property
    def supported(self) -> bool:
        return self._stove.is_feature_supported(self._binding)

    @property
    def available(self) -> bool:
        return self.supported and self._stove.is_integration_connected_to_cloud

    @property
    def value(self) -> float | None:
        values = self._values()
        if values is None or not self.supported:
            return None
        return get_counter_value(self._binding, values, self._stove.model_generation)
