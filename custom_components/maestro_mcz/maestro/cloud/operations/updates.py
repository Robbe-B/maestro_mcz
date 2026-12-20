"""Read firmware metadata from the independently acquired Cloud cache."""

from ...features.types import FeatureDefinition
from ...features.updates import FirmwareInfo
from ..binding_types import CloudFirmwareBinding, StoveGeneration
from ..stove import CloudStove


def supports_firmware_updates(stove: CloudStove) -> bool:
    """Require affirmative M2 model evidence; the historical M2 fallback is insufficient."""
    model = stove.Model
    return (
        model is not None
        and model.model_id == stove.ModelId
        and model.sensor_set_type_id == stove.SensorSetTypeId
        and model.model_configurations is not None
        and all(
            group.configurations is not None for group in model.model_configurations
        )
        and stove.model_generation is StoveGeneration.M2_PLUS
        and stove._cloud_provider.supports_firmware_metadata
        and stove.model_matcher.find_control("cod_for_spe_mqtt", "cod_for_spe_mqtt")
        is not None
    )


class CloudFirmwareReading:
    """Expose fresh installed metadata even when the latest candidate is unknown.

    Complete candidate discovery can establish no applicable update. Otherwise
    incomplete candidates stay unknown; failed acquisition invalidates both.
    """

    def __init__(self, stove: CloudStove, binding: CloudFirmwareBinding) -> None:
        self._stove = stove
        self._binding = binding

    @property
    def definition(self) -> FeatureDefinition:
        return self._binding.feature

    @property
    def supported(self) -> bool:
        return supports_firmware_updates(self._stove)

    @property
    def value(self) -> FirmwareInfo | None:
        return self._stove._cloud_provider.firmware.get(self._binding.group)

    @property
    def available(self) -> bool:
        provider = self._stove._cloud_provider
        value = self.value
        return (
            self.supported
            and provider.live_enabled
            and provider.firmware_update_success
            and value is not None
            and value.installed_version is not None
        )
