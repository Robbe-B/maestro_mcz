"""Explicit single-word actions over the owned BLE command lifecycle."""

from collections.abc import Callable, Iterable, Sequence

from ...features.catalogue import (
    ResolvedFeature,
    feature_instance_key,
    match_feature_entry,
    take_retained,
)
from ...features.errors import FeatureUnavailable
from ...features.types import Action
from ..binding_types import BleActionBinding, BleRegisterWrite


class BleAction:
    """Request an advertised action without inventing an observed result."""

    def __init__(
        self,
        binding: BleActionBinding,
        connected: Callable[[], bool],
        write: BleRegisterWrite,
    ) -> None:
        self.binding = binding
        self.definition = binding.feature
        self._connected = connected
        self._write = write
        self.enabled: Callable[[], bool] = lambda: False

    @property
    def supported(self) -> bool:
        return self.enabled()

    @property
    def available(self) -> bool:
        return self.supported and self._connected()

    def _require_available(self) -> None:
        if not self.available:
            raise FeatureUnavailable("BLE action is no longer available")

    async def invoke(self) -> None:
        self._require_available()
        await self._write(
            self.binding.write_address,
            self.binding.value,
            validate=self._require_available,
        )


def prepare_actions(
    bindings: Sequence[BleActionBinding],
    connected: Callable[[], bool],
    write: BleRegisterWrite,
    declarations: Sequence[ResolvedFeature[Action]],
    previous: Iterable[Action],
) -> list[ResolvedFeature[Action]]:
    """Retain actions while refreshing model permission independently of live values."""
    retained = [item for item in previous if isinstance(item, BleAction)]
    prepared: list[ResolvedFeature[Action]] = []
    consumed: set[int] = set()
    for binding in bindings:
        operation = take_retained(retained, lambda item: item.binding == binding)
        declaration = match_feature_entry(
            declarations,
            feature_instance_key(
                binding.feature, binding.presentation_key, binding.identity_suffix
            ),
            consumed,
        )
        if operation is None:
            operation = BleAction(binding, connected, write)
        operation.enabled = (
            declaration.action_enabled
            if declaration is not None and declaration.action_enabled is not None
            else lambda: False
        )
        prepared.append(
            ResolvedFeature(
                operation, binding.presentation_key, binding.identity_suffix
            )
        )
    for operation in retained:
        operation.enabled = lambda: False
    return prepared
