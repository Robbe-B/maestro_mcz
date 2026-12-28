"""Verify the semantic climate boundary without exposing Cloud bindings to HA."""

from copy import deepcopy
from datetime import UTC
from unittest.mock import AsyncMock, Mock, PropertyMock, patch

import pytest
from homeassistant.components.climate import ClimateEntityFeature, HVACAction, HVACMode
from homeassistant.const import EntityCategory

from custom_components.maestro_mcz.climate import MczClimateEntity
from custom_components.maestro_mcz.const import M1_BOARD_TYPES
from custom_components.maestro_mcz.entity_description import StoveEntityDescription
from custom_components.maestro_mcz.maestro.cloud import (
    binding_types,
    feature_bindings,
)
from custom_components.maestro_mcz.maestro.cloud.features import (
    prepare_features as prepare_cloud_features,
)
from custom_components.maestro_mcz.maestro.cloud.responses.model import (
    Configuration,
    ModelConfiguration,
)
from custom_components.maestro_mcz.maestro.features.climate import (
    ClimateCapabilities,
    ClimateFeature,
    ClimateState,
    HeatingActivity,
)
from custom_components.maestro_mcz.maestro.features.errors import FeatureUnavailable


def cloud_climate(stove):
    """Resolve the same composite used by platforms before any platform is set up."""
    stove._model_features = None
    features = prepare_cloud_features(stove, lambda: UTC)
    return features.climates[0].operation if features.climates else None


@pytest.mark.parametrize(
    "generation",
    [binding_types.StoveGeneration.M1, binding_types.StoveGeneration.M2_PLUS],
)
async def test_bootloader_bootstrap_waits_for_status_without_warning(
    stove, coordinator, caplog, generation
):
    """Model-first startup must not warn before Status, and the same entity gains known presets."""
    # 1. Models are prepared before the first Status, just as during normal setup.
    status = stove.Status
    status.sm_vs_bootloader = "1.3"
    stove._cloud_provider._status = None
    stove._model_features = None
    caplog.clear()
    with patch.object(
        type(stove),
        "SensorSetTypeId",
        PropertyMock(
            return_value=(
                next(iter(M1_BOARD_TYPES))
                if generation is binding_types.StoveGeneration.M1
                else stove.SensorSetTypeId
            )
        ),
    ):
        coordinator.reconcile_features()
        feature = coordinator.stoves[stove.UniqueCode].features.climates[0].operation
        entity = MczClimateEntity(
            coordinator,
            stove.UniqueCode,
            feature,
            StoveEntityDescription(
                identity_suffix="climate", name=None, translation_key="main_climate"
            ),
        )
        assert entity.min_temp == 5
        assert entity.max_temp == 35
        assert feature.capabilities.power_control
        if generation is binding_types.StoveGeneration.M1:
            assert entity.preset_modes is None
        assert "bootloader" not in caplog.text
        assert "Model control climate_presets is deferred" not in caplog.text

        # 2. First observed Status supplies compatibility without changing the model.
        stove._cloud_provider._status = status
        coordinator.reconcile_features()
        entity._handle_coordinator_update_internal()

        # 3. Ordinary reconciliation updates the retained entity, not a reload.
        retained = coordinator.stoves[stove.UniqueCode].features.climates[0].operation
        assert retained is feature
        assert entity.preset_modes == ["manual", "auto", "comfort"]
        assert "bootloader" not in caplog.text


@pytest.mark.parametrize("bootloader", [None, "", "unknown", "1.2beta", 13])
async def test_observed_missing_bootloader_warns_once_until_valid_recovery(
    stove, coordinator, caplog, bootloader
):
    """Missing observed compatibility warns once per unresolved episode, never from model-only bootstrap."""
    # 1. Startup has model support but no Status evidence yet.
    status = stove.Status
    status.sm_vs_bootloader = bootloader
    stove._cloud_provider._status = None
    stove._model_features = None
    with patch.object(
        type(stove),
        "SensorSetTypeId",
        PropertyMock(return_value=next(iter(M1_BOARD_TYPES))),
    ):
        coordinator.reconcile_features()
        caplog.clear()

        # 2. Repeated observations of missing/invalid compatibility retain safe controls.
        stove._cloud_provider._status = status
        for _ in range(3):
            coordinator.reconcile_features()
        feature = coordinator.stoves[stove.UniqueCode].features.climates[0].operation
        assert feature.capabilities.presets is None
        assert feature.capabilities.power_control
        assert feature.capabilities.target_temperature_range == (5, 35)
        assert caplog.text.count("Cannot determine bootloader version") == 1

        stove._cloud_provider._status = None
        coordinator.reconcile_features()
        stove._cloud_provider._status = status
        coordinator.reconcile_features()
        assert caplog.text.count("Cannot determine bootloader version") == 1

        # 3. Recovery clears the episode; later loss warns once and defers presets again.
        status.sm_vs_bootloader = "1.3"
        coordinator.reconcile_features()
        assert feature.capabilities.presets == ("manual", "auto", "comfort")
        status.sm_vs_bootloader = bootloader
        for _ in range(3):
            coordinator.reconcile_features()
        assert feature.capabilities.presets is None
        assert caplog.text.count("Cannot determine bootloader version") == 2


async def test_missing_bootloader_warning_restarts_for_a_changed_model(stove, caplog):
    """A genuinely changed model owns a fresh warning lifecycle without repeated polling warnings."""
    # 1. Status was acquired but lacks a usable version for this M1 model.
    stove.Status.sm_vs_bootloader = None
    with patch.object(
        type(stove),
        "SensorSetTypeId",
        PropertyMock(return_value=next(iter(M1_BOARD_TYPES))),
    ):
        prepare_cloud_features(stove, lambda: UTC)
        assert caplog.text.count("Cannot determine bootloader version") == 1
        caplog.clear()

        # 2. A new model definition is reconciled while the missing evidence persists.
        stove._model = deepcopy(stove.Model)
        stove.Model.model_name = "Replacement synthetic model"
        prepare_cloud_features(stove, lambda: UTC)
        prepare_cloud_features(stove, lambda: UTC)

        # 3. New metadata warrants one warning, not one on every preparation.
        assert caplog.text.count("Cannot determine bootloader version") == 1


async def test_platform_consumes_only_semantic_climate(coordinator, stove):
    """Present heating and temperatures without needing any Cloud control description."""
    # 1. A transport supplies only room-heating meaning and command outcomes.
    feature = Mock(spec=ClimateFeature)
    feature.capabilities = ClimateCapabilities(True, (5, 35), ("manual", "auto"))
    feature.available = True
    feature.state = ClimateState(True, HeatingActivity.PREHEATING, 19.5, 23, "auto")
    feature.set_heating_enabled = AsyncMock(return_value=False)
    feature.set_target_temperature = AsyncMock(return_value=True)
    feature.set_preset = AsyncMock(return_value=True)

    # 2. Create HA presentation, then request an unchanged mode and a new target.
    description = StoveEntityDescription(
        identity_suffix="climate",
        name=None,
        translation_key="main_climate",
        enabled_by_default=False,
        category=EntityCategory.CONFIG,
    )
    item = MczClimateEntity(coordinator, stove.UniqueCode, feature, description)
    await item.async_set_hvac_mode(HVACMode.HEAT)
    coordinator.update_data_after_set.assert_not_awaited()
    await item.async_set_temperature(temperature=24.5)

    # 3. Distinct readings and command outcomes drive the display and refresh.
    assert item.hvac_mode == HVACMode.HEAT
    assert item.hvac_action == HVACAction.PREHEATING
    assert item.native_current_temperature == 19.5
    assert item.native_target_temperature == 23
    assert item.unique_id == stove.UniqueCode
    assert not item.entity_registry_enabled_default
    assert item.entity_category is EntityCategory.CONFIG
    assert item.translation_key == "main_climate"
    feature.set_target_temperature.assert_awaited_once_with(24.5)
    coordinator.update_data_after_set.assert_awaited_once()
    feature.available = False
    assert not item.available


@pytest.mark.parametrize("bootloader,legacy", [("1.2.9", True), ("1.10", False)])
async def test_cloud_preserves_legacy_preset_values(
    stove, configuration, controller, bootloader, legacy
):
    """Keep advertised presets while choosing the exact command types an older stove needs."""
    # 1. An M1 stove advertises standard modes and alternate older commands.
    renamed_sensors = {
        "com_on_off": "m1_stato_stufa",
        "mod_funz": "m1_mod_lav_att",
        "cod_for_spe_mqtt": "m1_cod_for_spe_mqtt",
    }
    for group in stove.Model.model_configurations:
        if group.configuration_name == "cod_for_spe_mqtt":
            group.configuration_name = "PING STOVE"
            group.configurations[0].mappings = {
                "C|RecuperoParametri": 0,
                "C|RecuperoInfo": 1,
            }
        if group.configuration_name == "set_mod":
            group.configurations[0].variants.extend(["overnight", "power"])
            group.configurations[0].mappings.update({"overnight": 3, "power": 4})
        for sensor in group.configurations:
            if sensor.sensor_name in renamed_sensors:
                sensor.sensor_name = renamed_sensors[sensor.sensor_name]
                sensor.sensor_id = f"id-{sensor.sensor_name}"
    for name, group_id, sensor in (
        (
            "Cambio_mod_2MOD",
            "legacy-mode",
            configuration("m1_automode", "boolean"),
        ),
        (
            "Ricetta Pellet",
            "legacy-recipe",
            configuration(
                "m1_mod_lav_att",
                Variants=["overnight", "comfort", "power"],
                Mappings={"overnight": 12, "comfort": 23, "power": 14},
            ),
        ),
    ):
        stove.Model.model_configurations.append(
            ModelConfiguration(
                {
                    "ConfigurationName": name,
                    "ConfigurationId": group_id,
                    "Timed": False,
                    "Limitations": None,
                    "Configurations": [sensor],
                }
            )
        )
    stove.Status.sm_vs_bootloader = bootloader
    assert stove.model_generation is binding_types.StoveGeneration.M1

    # 2. Discover the composite, then request automatic and Comfort modes.
    feature = cloud_climate(stove)
    assert feature is not None
    assert feature.capabilities.presets == (
        "manual",
        "auto",
        "comfort",
        "overnight",
        "turbo",
    )
    assert await feature.set_preset("auto")
    auto_call = controller.activate_program_with_commands_for_stove.await_args
    auto_command = auto_call.args[4][0]
    assert await feature.set_preset("comfort")
    comfort_call = controller.activate_program_with_commands_for_stove.await_args
    comfort_command = comfort_call.args[4][0]

    # 3. Older firmware needs booleans and its own recipe values, not shared defaults.
    expected_auto = True if legacy else 1
    assert auto_command.Value == expected_auto
    assert type(auto_command.Value) is type(expected_auto)
    assert auto_call.args[2] == ("legacy-mode" if legacy else "config-set_mod")
    assert comfort_command.Value == (23 if legacy else 2)
    assert type(comfort_command.Value) is int
    assert comfort_call.args[2] == ("legacy-recipe" if legacy else "config-set_mod")
    stove.Status.mod_lav_att = "dynamic"
    assert feature.state.preset == "auto"
    assert stove.Status.mod_lav_att == "dynamic"


async def test_cloud_preset_aliases_do_not_mutate_model(stove, controller):
    """Keep Cloud metadata unchanged when presenting and sending the Auto preset."""
    # 1. Keep a copy of the stove's raw preset names and mappings.
    configuration = stove.find_group("set_mod")
    original_mappings = deepcopy(configuration.configurations[0].mappings)
    feature = cloud_climate(stove)
    assert feature is not None

    # 2. Discover again and choose the user-facing alias on the first feature.
    second_feature = cloud_climate(stove)
    assert await feature.set_preset("auto")

    # 3. Both consumers see Auto, without adding aliases to the shared Cloud reply.
    assert second_feature.capabilities.presets == ("manual", "auto", "comfort")
    assert configuration.configurations[0].mappings == original_mappings
    activation = controller.activate_program_with_commands_for_stove.await_args
    assert activation.args[4][0].Value == 1


async def test_cloud_power_toggle_and_support_loss(
    stove, configuration, controller, monkeypatch
):
    """Use exact numeric power values and reject commands after composite support is lost."""
    # 1. The model supplies integer power values, while all controls are supported.
    power_group = stove.find_group("Spegnimento")
    power_group.configurations[0] = Configuration(
        configuration(
            "com_on_off", "int", Variants=["on", "off"], Mappings={"on": 7, "off": 4}
        )
    )
    feature = cloud_climate(stove)
    assert feature is not None
    assert feature.available

    # 2. Ignore unchanged heating, then request the explicit numeric off value.
    assert not await feature.set_heating_enabled(True)
    assert await feature.set_heating_enabled(False)
    activation = controller.activate_program_with_commands_for_stove.await_args
    command = activation.args[4][0]
    assert command.Value == 4
    assert type(command.Value) is int

    # 3. Losing a bound control disables the composite and blocks another write.
    monkeypatch.setattr(stove, "is_feature_supported", lambda definition: False)
    assert not feature.available
    with pytest.raises(FeatureUnavailable):
        await feature.set_target_temperature(24)
    controller.activate_program_with_commands_for_stove.assert_awaited_once()


def test_missing_controls_do_not_advertise_optional_capabilities(
    coordinator, stove, monkeypatch
):
    """Keep power available without pretending an absent target or preset is controllable."""
    # 1. This stove advertises power but neither optional room-heating control.
    monkeypatch.setattr(feature_bindings, "supported_room_thermostats", [])
    monkeypatch.setattr(feature_bindings, "supported_climate_modes", [])
    feature = cloud_climate(stove)
    assert feature is not None

    # 2. Build the same composite HA entity from its reduced semantic capabilities.
    description = StoveEntityDescription(
        identity_suffix="climate", name=None, translation_key="main_climate"
    )
    item = MczClimateEntity(coordinator, stove.UniqueCode, feature, description)

    # 3. Measured room temperature remains distinct from an unsupported target.
    assert item.available
    assert item.native_current_temperature == 20.5
    assert item.native_target_temperature is None
    assert item.preset_modes is None
    assert not item.supported_features & ClimateEntityFeature.TARGET_TEMPERATURE
    assert not item.supported_features & ClimateEntityFeature.PRESET_MODE
