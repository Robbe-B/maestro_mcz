"""Match feature bindings to the fields and controls in a Cloud model."""

from collections.abc import Sequence
from enum import Enum, auto

from ...const import M1_BOARD_TYPES
from ..features.installation import (
    InstallationFacts,
    InstallationInput,
    ModelRequirement,
)
from .binding_types import CloudFeatureBinding, StoveGeneration
from .model_value_reader import installation_facts
from .responses.model import (
    Model,
    ModelConfiguration,
    SensorConfiguration,
    SensorConfigurationMultipleModes,
)
from .responses.state import State


def get_control_names(binding: CloudFeatureBinding) -> tuple[str, ...]:
    """Try declared names against the model, independently of the detected generation."""
    if binding.sensor_set_name_m1 is not None or binding.sensor_set_name_m2 is not None:
        names: tuple[str | None, ...] = (
            binding.sensor_set_name_m2,
            binding.sensor_set_name_m1,
        )
    else:
        names = (binding.sensor_set_name,)
    return tuple(name for name in names if name is not None)


def get_model_generation(
    model: Model | None, sensor_set_type_id: str
) -> StoveGeneration:
    """Recognize known M1 boards and advertised M1 ping controls from metadata."""
    if model is not None:
        if sensor_set_type_id in M1_BOARD_TYPES:
            return StoveGeneration.M1
        matcher = CloudModelMatcher(model, None, StoveGeneration.M2_PLUS)
        if matcher.find_control("PING STOVE", "m1_cod_for_spe_mqtt") is not None:
            return StoveGeneration.M1
    return StoveGeneration.M2_PLUS


class BleModelEligibility(Enum):
    """Distinguish confirmed M2 hardware from Cloud's legacy generation default."""

    INVALID_METADATA = auto()
    M1_UNSUPPORTED = auto()
    M2_UNCONFIRMED = auto()
    CONFIRMED = auto()


def get_ble_model_eligibility(
    model: Model | None, model_id: str, sensor_set_type_id: str
) -> BleModelEligibility:
    """Check cached Cloud evidence before offering Bluetooth for a physical stove."""
    if (
        model is None
        or not model_id
        or not sensor_set_type_id
        or model.model_id != model_id
        or model.sensor_set_type_id != sensor_set_type_id
        or model.model_configurations is None
        or any(group.configurations is None for group in model.model_configurations)
    ):
        return BleModelEligibility.INVALID_METADATA
    if get_model_generation(model, sensor_set_type_id) is StoveGeneration.M1:
        return BleModelEligibility.M1_UNSUPPORTED
    matcher = CloudModelMatcher(model, None, StoveGeneration.M2_PLUS)
    if matcher.find_control("cod_for_spe_mqtt", "cod_for_spe_mqtt") is None:
        return BleModelEligibility.M2_UNCONFIRMED
    return BleModelEligibility.CONFIRMED


class CloudModelMatcher:
    """Try feature bindings in order against one cached Cloud model."""

    def __init__(
        self,
        model: Model | None,
        state: State | None,
        generation: StoveGeneration,
    ) -> None:
        self.model = model
        self.state = state
        self.generation = generation

    def find_group(self, group_name: str) -> ModelConfiguration | None:
        """Find a command group, ignoring case and surrounding whitespace."""
        if self.model is None:
            return None
        assert self.model.model_configurations is not None
        return next(
            (
                group
                for group in self.model.model_configurations
                if group.configuration_name is not None
                and group_name is not None
                and (
                    group.configuration_name.lower().strip()
                    == group_name.lower().strip()
                )
            ),
            None,
        )

    def find_control(
        self, group_name: str, sensor_name: str | None
    ) -> SensorConfiguration | None:
        """Find a control within a group; sensor names keep their whitespace."""
        model_configuration = self.find_group(group_name)
        if model_configuration is None:
            return None
        assert model_configuration.configurations is not None
        sensor_configuration = next(
            (
                control
                for control in model_configuration.configurations
                if control.sensor_name is not None
                and sensor_name is not None
                and (control.sensor_name.lower() == sensor_name.lower())
            ),
            None,
        )
        if sensor_configuration is not None:
            return SensorConfiguration(
                sensor_configuration, model_configuration.configuration_id
            )
        return None

    def is_feature_supported(
        self, binding: CloudFeatureBinding, *, measured_temperature: bool | None = None
    ) -> bool:
        """Admit live operations only on confirmed normalized eligibility.

        Restricted Cloud operations historically require a State snapshot even
        for a model-only rule. Metadata decoding does not grant that live evidence.
        """
        if binding.installation_rule is not None and self.state is None:
            return False
        return (
            self.requirement(
                binding, measured_temperature=measured_temperature
            ).evaluate(installation_facts(self.state, self.generation))
            is True
        )

    def requirement(
        self,
        binding: CloudFeatureBinding,
        *,
        measured_temperature: bool | None = None,
    ) -> ModelRequirement:
        """Normalize Cloud model and selector declarations once for shared evaluation."""
        rule = binding.installation_rule
        if rule is None:
            return ModelRequirement()
        if isinstance(rule, dict):
            rule = rule.get(self.generation)
            if rule is None:
                return ModelRequirement(False)
        if rule.generation is not self.generation:
            return ModelRequirement(False)
        model_name = self.model.model_name if self.model is not None else None
        support = (
            None if model_name is None else rule.eligibility.supports_model(model_name)
        )
        measured = (
            binding.requires_temperature_probe
            if measured_temperature is None
            else measured_temperature
        )
        accepted = (
            rule.eligibility.measured_temperature_installations
            if measured
            else rule.eligibility.supported_installations
        )
        inputs: dict[str, InstallationInput] = {
            "conf_imp": "heating_water",
            "ingr_ntc3": "domestic_water",
            "ingr_ntc2": "buffer",
        }
        return ModelRequirement(
            support, inputs.get(rule.installation_sensor_get_name or ""), accepted
        )

    def model_support(self, binding: CloudFeatureBinding) -> bool | None:
        """Return static eligibility, or None when installation facts are missing.

        A true result establishes only the model description, never an implemented
        reading, command or current permission.
        """
        return self.requirement(binding).evaluate(InstallationFacts())

    def match_first[T: CloudFeatureBinding](
        self, bindings: Sequence[T]
    ) -> tuple[T, SensorConfiguration] | None:
        """Return the first eligible binding with its declared control."""
        for binding in bindings:
            if not self.is_feature_supported(binding):
                continue
            if binding.sensor_set_config_name is not None:
                matching_configuration = self.find_control(
                    binding.sensor_set_config_name, binding.sensor_set_name
                )
                if matching_configuration is not None:
                    return (binding, matching_configuration)
        return None

    def match_all[T: CloudFeatureBinding](
        self, bindings: Sequence[T]
    ) -> list[tuple[T, SensorConfiguration]] | None:
        """Return eligible bindings with their declared controls, in input order."""
        matches = []
        for binding in bindings:
            if not self.is_feature_supported(binding):
                continue
            if binding.sensor_set_config_name is not None:
                matching_configuration = self.find_control(
                    binding.sensor_set_config_name, binding.sensor_set_name
                )
                if matching_configuration is not None:
                    matches.append((binding, matching_configuration))
        if matches:
            return matches
        return None

    def match_by_mode[T: CloudFeatureBinding](
        self, bindings: Sequence[T]
    ) -> list[tuple[T, SensorConfigurationMultipleModes]] | None:
        """Keep each eligible binding's controls grouped by operating mode."""
        matches = []
        for binding in bindings:
            if not self.is_feature_supported(binding):
                continue
            mode_controls: dict[str, SensorConfiguration] = {}
            if binding.mode_to_configuration_name_mapping is not None:
                for mode in binding.mode_to_configuration_name_mapping:
                    matching_configuration = self.find_control(
                        binding.mode_to_configuration_name_mapping[mode],
                        binding.sensor_set_name,
                    )
                    if matching_configuration is not None:
                        mode_controls[mode] = matching_configuration
            if mode_controls is not None and len(mode_controls) > 0:
                matches.append(
                    (binding, SensorConfigurationMultipleModes(mode_controls))
                )
        if matches:
            return matches
        return None

    def match_supported[T: CloudFeatureBinding](
        self, bindings: Sequence[T]
    ) -> list[tuple[T, SensorConfiguration]] | None:
        """Select declared generation-specific commands, then match their advertised names."""
        return self.match_model_controls(
            [binding for binding in bindings if self.is_feature_supported(binding)]
        )

    def match_model_controls[T: CloudFeatureBinding](
        self, bindings: Sequence[T]
    ) -> list[tuple[T, SensorConfiguration]] | None:
        """Match model declarations only, without granting runtime eligibility."""
        matches = []
        for binding in bindings:
            if binding.sensor_set_config_name is None:
                continue
            for sensor_name in get_control_names(binding):
                configuration = self.find_control(
                    binding.sensor_set_config_name, sensor_name
                )
                if configuration is not None:
                    matches.append((binding, configuration))
        return matches or None

    def match_first_supported[T: CloudFeatureBinding](
        self, bindings: Sequence[T]
    ) -> tuple[T, SensorConfiguration] | None:
        """Find the first supported command, preserving binding and alias order."""
        for binding in bindings:
            matches = self.match_supported([binding])
            if matches:
                return matches[0]
        return None
