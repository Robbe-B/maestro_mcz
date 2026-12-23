"""Human-readable scenarios for Cloud HYDRO water-heater controls."""

import logging
from copy import copy
from dataclasses import replace
from datetime import UTC
from unittest.mock import Mock, patch

import pytest
from homeassistant.components.water_heater import WaterHeaterEntityFeature
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_component import EntityComponent
from homeassistant.helpers.translation import async_get_translations

from custom_components.maestro_mcz.const import M1_BOARD_TYPES
from custom_components.maestro_mcz.entity_descriptions import ENTITY_DESCRIPTIONS
from custom_components.maestro_mcz.maestro.cloud import (
    feature_bindings,
)
from custom_components.maestro_mcz.maestro.cloud.binding_types import (
    ControlValueType,
    StoveGeneration,
)
from custom_components.maestro_mcz.maestro.cloud.controller.controller import (
    MaestroConnectionException,
)
from custom_components.maestro_mcz.maestro.cloud.features import (
    prepare_features as prepare_cloud_features,
)
from custom_components.maestro_mcz.maestro.cloud.responses.model import (
    Model,
    ModelConfiguration,
)
from custom_components.maestro_mcz.maestro.cloud.responses.state import State
from custom_components.maestro_mcz.sensor import async_setup_entry as setup_sensors
from custom_components.maestro_mcz.water_heater import async_setup_entry


@pytest.fixture(params=["M1", "M2"])
def water_stove(stove, configuration, request):
    """Advertise all targets, while letting installation data select real tanks.

    M1 uses two probe inputs; M2 uses one installation number. Advertising
    three commands must not itself create three installed circuits.
    """
    stove.Model.model_name = "Hydro Stove - 1 Fan"
    is_m1 = request.param == "M1"
    if is_m1:
        stove.Model.model_configurations.append(
            ModelConfiguration(
                {
                    "ConfigurationName": "PING STOVE",
                    "ConfigurationId": "m1-ping",
                    "Timed": False,
                    "Limitations": None,
                    "Configurations": [configuration("m1_cod_for_spe_mqtt")],
                }
            )
        )
    bindings = (
        [
            ("temp_avanzate", "m1_set_cald", "50", "80"),
            ("temp_avanzate", "m1_set_boiler", "10", "60"),
            ("temp_avanzate", "m1_set_puffer", "45", "80"),
        ]
        if is_m1
        else [
            ("cmd_temp_set_caldaia", "set_cald", "50", "80"),
            ("RA_Boiler", "set_boiler", "55", "75"),
            ("RA_puffer", "set_puffer", "55", "75"),
        ]
    )
    groups = {}
    for group, sensor, minimum, maximum in bindings:
        groups.setdefault(group, []).append(
            configuration(sensor, Min=minimum, Max=maximum)
        )
    for group, controls in groups.items():
        stove.Model.model_configurations.append(
            ModelConfiguration(
                {
                    "ConfigurationName": group,
                    "ConfigurationId": f"water-{group}",
                    "Timed": False,
                    "Limitations": None,
                    "Configurations": controls,
                }
            )
        )
    if is_m1:
        stove.State.conf_imp = -1  # No installation number; M1 uses probe inputs.
        stove.State.ingr_ntc2 = 0  # Buffer temperature probe.
        stove.State.ingr_ntc3 = 255  # Storage input disconnected.
    else:
        stove.State.conf_imp = 6  # M2 heating plus a buffer temperature probe.
        stove.State.ingr_ntc2 = 1  # M2 buffer probe input, unlike M1's probe code 0.
        stove.State.ingr_ntc3 = 0  # M2 storage input disconnected.
    stove.State.temp_caldaia = 22
    stove.State.set_cald = 60
    stove.State.temp_puffer = 42
    stove.State.set_puffer = 48 if is_m1 else 70
    stove.State.temp_bollitore = 255  # Disconnected temperature probe, not 255 degrees.
    stove.State.set_boiler = 50 if is_m1 else 60
    return stove


async def discover_water_heaters(hass, entry):
    """Run the real platform factory and name the resulting circuits clearly."""
    added = Mock()
    entry.runtime_data.coordinator.reconcile_features()
    await async_setup_entry(hass, entry, added)
    return {entity.translation_key: entity for entity in added.call_args.args[0]}


def matched_water_control(stove, target_field="set_cald"):
    """Find the advertised Cloud control without reaching through an HA entity."""
    definitions = [
        definition
        for definition in feature_bindings.supported_water_heaters
        if definition.sensor_get_name == target_field
        and definition.stove_model_generation is stove.model_generation
    ]
    matches = stove.match_supported(definitions)
    assert matches
    return matches[0][1].configuration


@pytest.mark.parametrize("recognized_heating_group", [False, True])
async def test_heating_water_requires_its_recognized_command_group(
    hass, entry, coordinator, stove, controller, configuration, recognized_heating_group
):
    """Do not enable heating-water writes merely because another group has the same target."""
    # 1. This HYDRO installation has heating water and a domestic hot-water probe.
    stove.Model.model_name = "Hydro Stove - 1 Fan"
    stove.State.conf_imp = 4
    stove.State.temp_caldaia = 54.3
    stove.State.set_cald = 80
    stove.State.temp_bollitore = 47.1
    stove.State.set_boiler = 70
    groups = [
        ("Set temp", "set_cald", "50.0", "100.0"),
        ("temp_avanzate", "set_cald", "50.0", "1000.0"),
        ("RA_Boiler", "set_boiler", "55", "75"),
    ]
    if recognized_heating_group:
        groups.append(("cmd_temp_set_caldaia", "set_cald", "50", "90"))
    for group, command, minimum, maximum in groups:
        stove.Model.model_configurations.append(
            ModelConfiguration(
                {
                    "ConfigurationName": group,
                    "ConfigurationId": f"target-{group}",
                    "Timed": False,
                    "Limitations": None,
                    "Configurations": [
                        configuration(command, "double", Min=minimum, Max=maximum)
                    ],
                }
            )
        )

    # 2. Only recognized command groups may create heaters.
    added = Mock()
    coordinator.reconcile_features()
    await async_setup_entry(hass, entry, added)
    heaters = added.call_args.args[0]
    expected_heaters = {"domestic_hot_water"}
    if recognized_heating_group:
        expected_heaters.add("heating_water")
    assert {heater.translation_key for heater in heaters} == expected_heaters

    # 3. A supported heater keeps its own address and bounds; no other group is used.
    if recognized_heating_group:
        heating = next(
            item for item in heaters if item.translation_key == "heating_water"
        )
        component = EntityComponent(logging.getLogger(__name__), "water_heater", hass)
        await component.async_add_entities(heaters)
        published = hass.states.get(heating.entity_id)
        assert published.attributes["current_temperature"] == 54.3
        assert published.attributes["temperature"] == 80
        assert published.attributes["min_temp"] == 50
        assert published.attributes["max_temp"] == 90
        assert heating.unique_id == f"{stove.UniqueCode}-set_cald"
        assert er.async_get(hass).async_get(heating.entity_id).disabled_by is None
        await heating.async_set_temperature(temperature=85.5)
        activation = controller.activate_program_with_commands_for_stove.await_args
        assert activation.args[2] == "target-cmd_temp_set_caldaia"
        assert activation.args[4][0].SensorId == "id-set_cald"
        assert activation.args[4][0].Value == 85.5
        coordinator.update_data_after_set.assert_awaited_once()
    else:
        controller.activate_program_with_commands_for_stove.assert_not_awaited()


async def test_duplicate_heater_definitions_keep_the_first_control(
    hass, entry, coordinator, water_stove, controller, monkeypatch, caplog
):
    """Keep one working heater and warn when duplicate declarations share its identity."""
    # 1. Two catalogue declarations match the same existing heating-water command.
    first_definition = next(
        definition
        for definition in feature_bindings.supported_water_heaters
        if definition.feature.key == "heating_water_setpoint"
        and definition.stove_model_generation is water_stove.model_generation
    )
    duplicate_definition = copy(first_definition)
    duplicate_definition.binding_id = f"{first_definition.binding_id}:duplicate-test"
    original_description = ENTITY_DESCRIPTIONS[first_definition.binding_id]
    monkeypatch.setitem(
        ENTITY_DESCRIPTIONS,
        duplicate_definition.binding_id,
        replace(original_description, name="Duplicate heating water"),
    )
    monkeypatch.setattr(
        feature_bindings,
        "supported_water_heaters",
        [*feature_bindings.supported_water_heaters, duplicate_definition],
    )

    # 2. Run normal discovery, including the shared unique-ID guard.
    added = Mock()
    coordinator.reconcile_features()
    await async_setup_entry(hass, entry, added)
    heaters = added.call_args.args[0]
    heating_controls = [
        heater for heater in heaters if heater.translation_key == "heating_water"
    ]

    # 3. The original control remains alongside the buffer heater, with one warning.
    assert len(heating_controls) == 1
    cloud_heating = [
        circuit
        for item in prepare_cloud_features(water_stove, lambda: UTC).water_heaters
        for circuit in [item.operation]
        if circuit.definition.key == "heating_water_setpoint"
    ]
    assert cloud_heating[0]._binding is first_definition
    assert heating_controls[0].unique_id == f"{water_stove.UniqueCode}-set_cald"
    assert heating_controls[0]._description is original_description
    assert {heater.translation_key for heater in heaters} == {
        "heating_water",
        "buffer_tank",
    }
    warnings = [
        record.message
        for record in caplog.records
        if record.name == "custom_components.maestro_mcz.entity"
    ]
    assert len(warnings) == 1
    warning = warnings[0]
    assert f"water_heater unique ID {water_stove.UniqueCode}-set_cald" in warning
    assert "Duplicate heating water" in warning
    assert "entity=set_cald" in warning
    await heating_controls[0].async_set_temperature(temperature=60)
    activation = controller.activate_program_with_commands_for_stove.await_args
    assert activation.args[2] == f"water-{first_definition.sensor_set_config_name}"


@pytest.mark.parametrize(
    "installation", ["probe", "thermostat", "absent", "air", "no-command"]
)
async def test_temperature_sensors_follow_installed_probe_rules(
    hass, entry, coordinator, water_stove, installation
):
    """Only installed measuring circuits create sensors, independent of target commands."""
    # 1. Keep readings present even when the buffer has no temperature probe.
    is_m1 = water_stove.model_generation is StoveGeneration.M1
    water_stove.Status.temp_caldaia = 22
    water_stove.Status.temp_puffer = 42
    if installation == "thermostat":
        water_stove.State.ingr_ntc2 = 1
        water_stove.State.conf_imp = 5  # M2 buffer thermostat.
    elif installation == "absent":
        water_stove.State.ingr_ntc2 = 255  # M1 disconnected input.
        water_stove.State.conf_imp = 4  # M2 storage, not a buffer.
    elif installation == "air":
        water_stove.Model.model_name = "Air Stove - 1 Fan"
    elif installation == "no-command":
        water_stove.Model.model_configurations = [
            group
            for group in water_stove.Model.model_configurations
            if group.configuration_name
            not in {"temp_avanzate", "cmd_temp_set_caldaia", "RA_puffer"}
        ]

    # 2. Discover real sensor entities and publish their states.
    added = Mock()
    coordinator.reconcile_features()
    await setup_sensors(hass, entry, added)
    sensors = {
        entity.translation_key: entity
        for entity in added.call_args.args[0]
        if entity.translation_key in {"water_temperature", "puffer_temperature"}
    }
    expected = set() if installation == "air" else {"water_temperature"}
    if installation in {"probe", "no-command"}:
        expected.add("puffer_temperature")
    assert set(sensors) == expected
    component = EntityComponent(logging.getLogger(__name__), "sensor", hass)
    await component.async_add_entities(list(sensors.values()))
    if "water_temperature" in sensors:
        heating = sensors["water_temperature"]
        assert heating.unique_id == f"{water_stove.UniqueCode}-temp_caldaia"
        assert hass.states.get(heating.entity_id).state == "22"

    # 3. Losing the probe configuration clears its previously usable reading.
    if "puffer_temperature" in sensors:
        buffer = sensors["puffer_temperature"]
        assert buffer.unique_id == f"{water_stove.UniqueCode}-temp_puffer"
        assert hass.states.get(buffer.entity_id).state == "42"
        if is_m1:
            water_stove.State.ingr_ntc2 = 1  # Thermostat replaces the probe.
        else:
            water_stove.State.conf_imp = 5
        buffer._handle_coordinator_update()
        assert buffer.native_value is None
        assert hass.states.get(buffer.entity_id).state == STATE_UNAVAILABLE


@pytest.mark.parametrize("installation", ["probe", "thermostat", "absent", "air"])
async def test_domestic_temperature_sensor_requires_a_storage_probe(
    hass, entry, coordinator, water_stove, installation
):
    """Show storage temperature only with a probe, using its own reading and keeping zero."""
    # 1. Supply different readings so the sensor must select the storage State field.
    water_stove.State.temp_bollitore = 35
    water_stove.Status.temp_bollitore = 99
    water_stove.State.ingr_ntc3 = {
        "probe": 0,
        "thermostat": 1,
        "absent": 255,
        "air": 0,
    }[installation]
    water_stove.State.conf_imp = {"probe": 4, "thermostat": 3, "absent": 6, "air": 4}[
        installation
    ]
    if installation == "air":
        water_stove.Model.model_name = "Air Stove - 1 Fan"

    # 2. Discover the new sensor through the existing sensor platform.
    added = Mock()
    coordinator.reconcile_features()
    await setup_sensors(hass, entry, added)
    sensors = [
        entity
        for entity in added.call_args.args[0]
        if entity.translation_key == "domestic_hot_water_temperature"
    ]
    assert len(sensors) == (1 if installation == "probe" else 0)
    if not sensors:
        return
    sensor = sensors[0]
    component = EntityComponent(logging.getLogger(__name__), "sensor", hass)
    await component.async_add_entities(sensors)
    assert sensor.unique_id == f"{water_stove.UniqueCode}-temp_bollitore"
    assert hass.states.get(sensor.entity_id).state == "35"

    # 3. A genuine zero remains readable; replacing the probe clears the sensor.
    water_stove.State.temp_bollitore = 0
    sensor._handle_coordinator_update()
    assert hass.states.get(sensor.entity_id).state == "0"
    water_stove.State.ingr_ntc3 = 1  # M1 storage thermostat.
    water_stove.State.conf_imp = 3  # M2 storage thermostat.
    sensor._handle_coordinator_update()
    assert sensor.native_value is None
    assert hass.states.get(sensor.entity_id).state == STATE_UNAVAILABLE


@pytest.mark.parametrize(
    "board_name,model_name,buffer_input,expected_circuits,buffer_temperature",
    [
        pytest.param(
            "M1.Hydro",
            "Hydro Stove - 1 Fan",
            0,
            {"heating_water", "buffer_tank"},
            42,
            id="m1-buffer-probe-without-ping-control",
        ),
        pytest.param(
            "M1.Hydro",
            "Hydro Stove - 1 Fan",
            1,
            {"heating_water", "buffer_tank"},
            None,
            id="m1-buffer-thermostat-without-ping-control",
        ),
        pytest.param(
            "M1.Hydro",
            "Hydro Stove - 1 Fan",
            255,
            {"heating_water"},
            None,
            id="m1-disconnected-buffer-without-ping-control",
        ),
        pytest.param(
            "M1.Air",
            "Air Stove - 1 Fan",
            0,
            set(),
            None,
            id="m1-air-does-not-create-water-circuits",
        ),
        pytest.param(
            "M2",
            "Hydro Stove - 1 Fan",
            0,
            {"heating_water", "buffer_tank"},
            42,
            id="m2-buffer-layout-does-not-use-m1-input-codes",
        ),
    ],
)
async def test_full_setup_discovers_circuits_without_a_ping_control(
    hass,
    entry,
    controller,
    configuration,
    board_name,
    model_name,
    buffer_input,
    expected_circuits,
    buffer_temperature,
):
    """Load real HA circuits even when an older model omits the optional ping control."""
    # 1. Load Cloud metadata and readings before setup, not hand-built entities.
    # M1 identifies its board independently of ping and uses 0/1/255 for
    # a buffer probe, thermostat or disconnected input. Its layout may be -1.
    is_m1 = board_name != "M2"
    sensor_set_id = (
        next(key for key, name in M1_BOARD_TYPES.items() if name == board_name)
        if is_m1
        else "sensors-1"
    )
    controller.retrieve_linked_stove_infos.return_value[
        0
    ].node.sensor_set_type_id = sensor_set_id
    bindings = (
        [
            ("temp_avanzate", "m1_set_cald", "50.0", "80.0"),
            ("temp_avanzate", "m1_set_boiler", "10.0", "60.0"),
            ("temp_avanzate", "m1_set_puffer", "45.0", "80.0"),
        ]
        if is_m1
        else [
            ("cmd_temp_set_caldaia", "set_cald", "50.0", "80.0"),
            ("RA_Boiler", "set_boiler", "55.0", "75.0"),
            ("RA_puffer", "set_puffer", "55.0", "75.0"),
        ]
    )
    grouped_controls = {}
    for group_name, sensor_name, minimum, maximum in bindings:
        grouped_controls.setdefault(group_name, []).append(
            configuration(
                sensor_name, ControlValueType.DOUBLE.value, Min=minimum, Max=maximum
            )
        )
    controller.get_stove_model_for_stove.return_value = Model(
        {
            "ModelName": model_name,
            "ModelId": "model-1",
            "SensorSetTypeId": sensor_set_id,
            "SensorIds": [],
            "Properties": [],
            "ModelConfigurations": [
                {
                    "ConfigurationName": group_name,
                    "ConfigurationId": f"config-{group_name}",
                    "Timed": False,
                    "Limitations": None,
                    "Configurations": controls,
                }
                for group_name, controls in grouped_controls.items()
            ],
        }
    )
    controller.get_stove_state_for_stove.return_value = State(
        {
            "conf_imp": -1 if is_m1 else 6,  # M2 layout 6: buffer probe.
            "ingr_ntc2": buffer_input,
            "ingr_ntc3": 255 if is_m1 else 0,  # Storage input disconnected.
            "temp_caldaia": 22,
            "set_cald": 60,
            "temp_puffer": 42,
            "set_puffer": 48 if is_m1 else 70,
            "temp_bollitore": 255,  # Disconnected probe, not a reading.
            "set_boiler": 50 if is_m1 else 60,
        }
    )

    # 2. Run the complete integration setup with M1 in its second startup phase.
    status = controller.get_stove_status_for_stove.return_value
    status.stato_stufa = 5 if is_m1 else 3
    if is_m1:
        status.fase_op = "turning-on"
        status.sub_fase_op = "start-2"
        controller.get_stove_state_for_stove.return_value.state = "Start 2 a Freddo"
    with (
        patch(
            "custom_components.maestro_mcz.MaestroController", return_value=controller
        ),
        patch("custom_components.maestro_mcz._has_mocked_folder", return_value=None),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
    loaded_stove = next(iter(entry.runtime_data.coordinator.stoves.values()))
    loaded_cloud_stove = entry.runtime_data.coordinator.cloud_stove(
        loaded_stove.UniqueCode
    )
    expected_generation = StoveGeneration.M1 if is_m1 else StoveGeneration.M2_PLUS
    assert loaded_cloud_stove.model_generation is expected_generation
    registry = er.async_get(hass)
    registered_circuits = {
        item.translation_key: item
        for item in er.async_entries_for_config_entry(registry, entry.entry_id)
        if item.domain == "water_heater"
    }

    # 3. Keep shared power and real readings; never fabricate thermostat temperatures.
    assert set(registered_circuits) == expected_circuits
    if "heating_water" in expected_circuits:
        heating = hass.states.get(registered_circuits["heating_water"].entity_id)
        assert heating.state == "on"
        assert heating.attributes["current_temperature"] == 22
        assert heating.attributes["temperature"] == 60
        assert heating.attributes["min_temp"] == 50
        assert heating.attributes["max_temp"] == 80
    if "buffer_tank" in expected_circuits:
        buffer = hass.states.get(registered_circuits["buffer_tank"].entity_id)
        assert buffer.state == "on"
        assert buffer.attributes["current_temperature"] == buffer_temperature
        assert buffer.attributes["temperature"] == (48 if is_m1 else 70)
        assert buffer.attributes["min_temp"] == (45 if is_m1 else 55)
        assert buffer.attributes["max_temp"] == (80 if is_m1 else 75)
        if is_m1:
            assert "target_temp_step" not in buffer.attributes
        else:
            assert buffer.attributes["target_temp_step"] == 0.1


@pytest.mark.parametrize(
    "circuit,m1_bounds,m2_bounds",
    [
        ("heating_water", (50, 80), (50, 80)),
        ("domestic_hot_water", (10, 60), (55, 75)),
        ("buffer_tank", (45, 80), (55, 75)),
    ],
)
@pytest.mark.parametrize("live_heating_cap", [None, 65, 90])
async def test_published_limits_and_writes_use_each_matched_model_range(
    hass,
    entry,
    coordinator,
    water_stove,
    controller,
    circuit,
    m1_bounds,
    m2_bounds,
    live_heating_cap,
):
    """Publish each model's actual limits and enforce that same range on temperature writes."""
    is_m1 = water_stove.model_generation is StoveGeneration.M1
    # 1. Install the requested circuit, with generation-specific model ranges.
    if is_m1:
        water_stove.State.ingr_ntc3 = 0  # M1 storage probe alongside the buffer probe.
    elif circuit == "domestic_hot_water":
        water_stove.State.conf_imp = 4  # M2 storage probe installation.
    water_stove.State.temp_max_mand = live_heating_cap
    circuits = await discover_water_heaters(hass, entry)
    water_entity = circuits[circuit]
    component = EntityComponent(logging.getLogger(__name__), "water_heater", hass)
    await component.async_add_entities([water_entity])

    # 2. Read the actual limits published to HA, not just the range helper.
    minimum, model_maximum = m1_bounds if is_m1 else m2_bounds
    effective_maximum = model_maximum
    if not is_m1 and circuit == "heating_water" and live_heating_cap is not None:
        effective_maximum = min(model_maximum, live_heating_cap)
    published = hass.states.get(water_entity.entity_id)
    assert published.attributes["min_temp"] == minimum
    assert published.attributes["max_temp"] == effective_maximum
    assert published.attributes["target_temp_step"] == 1

    # 3. Accept both displayed endpoints and reject values outside that exact range.
    for endpoint in (minimum, effective_maximum):
        await water_entity.async_set_temperature(temperature=endpoint)
        activation = controller.activate_program_with_commands_for_stove.await_args
        assert activation.args[4][0].Value == endpoint
    controller.activate_program_with_commands_for_stove.reset_mock()
    for outside_range in (minimum - 1, effective_maximum + 1):
        with pytest.raises(ServiceValidationError):
            await water_entity.async_set_temperature(temperature=outside_range)
    controller.activate_program_with_commands_for_stove.assert_not_awaited()


async def test_updated_model_limits_preserve_zero_and_reach_the_ui(
    hass, entry, coordinator, water_stove
):
    """Use changed model metadata rather than fixed defaults or old UI limits."""
    # 1. Register heating with its originally advertised model range.
    circuits = await discover_water_heaters(hass, entry)
    heating = circuits["heating_water"]
    component = EntityComponent(logging.getLogger(__name__), "water_heater", hass)
    await component.async_add_entities([heating])

    # 2. The matched model now advertises a different range with a genuine zero minimum.
    control = matched_water_control(water_stove)
    control.min = "0"
    control.max = "55"
    heating._handle_coordinator_update()

    # 3. HA displays the new range, and commands use it without substituting defaults.
    published = hass.states.get(heating.entity_id)
    assert published.attributes["min_temp"] == 0
    assert published.attributes["max_temp"] == 55
    await heating.async_set_temperature(temperature=0)
    with pytest.raises(ServiceValidationError):
        await heating.async_set_temperature(temperature=56)


@pytest.mark.parametrize(
    "language,on_label,off_label",
    [
        ("en", "On", "Off"),
        ("de", "Ein", "Aus"),
        ("es", "Encendido", "Apagado"),
        ("fr", "Allumé", "Éteint"),
        ("it", "Acceso", "Spento"),
        ("nl", "Aan", "Uit"),
    ],
)
async def test_water_circuit_power_labels_are_loaded_by_home_assistant(
    hass, language, on_label, off_label
):
    """Translate shared power for every circuit without changing automation state values."""
    # 1. Load the same entity translations Home Assistant sends to its interface.
    translations = await async_get_translations(
        hass, language, "entity", {"maestro_mcz"}
    )

    # 2. Each circuit supplies display labels for both raw shared-power states.
    for circuit in ("heating_water", "domestic_hot_water", "buffer_tank"):
        prefix = f"component.maestro_mcz.entity.water_heater.{circuit}.state"
        assert translations[f"{prefix}.on"] == on_label

        # 3. Off is defined locally too, so neither label depends on a domain fallback.
        assert translations[f"{prefix}.off"] == off_label


@pytest.mark.parametrize(
    "power,m1_state,m2_state",
    [
        (0, "off", "off"),  # Both generations: off.
        (1, "off", "off"),  # M1: inactive, exact phase unknown; M2: turning off.
        (2, STATE_UNKNOWN, "on"),  # M2 standby; no established M1 meaning.
        (3, "on", "on"),  # M1 starting up; M2 starting up or working.
        (5, "on", STATE_UNKNOWN),  # M1 startup phase 2; no supported M2 mapping.
        (40, "off", STATE_UNKNOWN),  # M1 turning off.
        (41, "off", STATE_UNKNOWN),  # M1 cooling down.
        (46, "on", STATE_UNKNOWN),  # M1 standby, still enabled.
        (51, "off", STATE_UNKNOWN),  # M1 alarm.
        (None, STATE_UNKNOWN, STATE_UNKNOWN),
        (255, STATE_UNKNOWN, STATE_UNKNOWN),  # Not a supported power code.
        (True, STATE_UNKNOWN, STATE_UNKNOWN),
        ("3", STATE_UNKNOWN, STATE_UNKNOWN),
    ],
)
async def test_registered_state_reports_shared_power_not_temperature(
    hass, entry, coordinator, water_stove, power, m1_state, m2_state
):
    """Show known shared power in HA even when each circuit's temperature differs."""
    is_m1 = water_stove.model_generation is StoveGeneration.M1
    expected = m1_state if is_m1 else m2_state
    # 1. Register actual HA entities with valid heating and buffer temperatures.
    water_stove.Status.stato_stufa = power
    circuits = await discover_water_heaters(hass, entry)
    component = EntityComponent(logging.getLogger(__name__), "water_heater", hass)
    await component.async_add_entities(list(circuits.values()))

    # 2. Read the actual HA state, not only the entity's temperature properties.
    heating = hass.states.get(circuits["heating_water"].entity_id)
    buffer = hass.states.get(circuits["buffer_tank"].entity_id)
    assert heating.state == expected
    assert buffer.state == expected
    assert heating.attributes["current_temperature"] == 22
    assert heating.attributes["temperature"] == 60
    assert buffer.attributes["current_temperature"] == 42
    assert buffer.attributes["temperature"] == (48 if is_m1 else 70)
    assert heating.attributes["supported_features"] == int(
        WaterHeaterEntityFeature.TARGET_TEMPERATURE
    )
    assert "operation_list" not in heating.attributes

    # Missing power must clear a previous known state without discarding temperatures.
    water_stove.Status.stato_stufa = None
    for circuit in circuits.values():
        circuit._handle_coordinator_update()
        assert hass.states.get(circuit.entity_id).state == STATE_UNKNOWN

    # 3. A lost connection takes precedence over power and temperature readings.
    coordinator.last_update_success = False
    for circuit in circuits.values():
        circuit.async_write_ha_state()
        assert hass.states.get(circuit.entity_id).state == STATE_UNAVAILABLE


async def test_buffer_installation_keeps_targets_and_shared_power_separate(
    hass, entry, coordinator, water_stove, controller
):
    """Expose the installed buffer, not an absent storage tank or extra power switches."""
    # 1. Every target is advertised, but the installation has only a buffer probe.
    is_m1 = water_stove.model_generation is StoveGeneration.M1
    circuits = await discover_water_heaters(hass, entry)
    heating = circuits["heating_water"]
    buffer = circuits["buffer_tank"]
    assert set(circuits) == {"heating_water", "buffer_tank"}
    assert heating.unique_id == f"{water_stove.UniqueCode}-set_cald"
    assert buffer.unique_id == f"{water_stove.UniqueCode}-set_puffer"
    assert heating.native_current_temperature == 22
    assert heating.native_target_temperature == 60
    assert buffer.native_current_temperature == 42
    assert buffer.native_target_temperature == (48 if is_m1 else 70)
    assert buffer.target_temperature_step == 1
    assert buffer.supported_features == WaterHeaterEntityFeature.TARGET_TEMPERATURE
    assert buffer.operation_list is None

    # 2. Change the buffer target while the shared stove power is off.
    water_stove.Status.stato_stufa = 0
    controller.activate_program_with_commands_for_stove.reset_mock()
    await buffer.async_set_temperature(temperature=60)

    # 3. Send only the exact buffer command and schedule the usual refresh.
    activation = controller.activate_program_with_commands_for_stove.await_args
    assert activation.args[2] == ("water-temp_avanzate" if is_m1 else "water-RA_puffer")
    commands = activation.args[4]
    assert len(commands) == 1
    assert commands[0].SensorId == ("id-m1_set_puffer" if is_m1 else "id-set_puffer")
    assert commands[0].Value == 60
    assert type(commands[0].Value) is int
    coordinator.update_data_after_set.assert_awaited_once()


@pytest.mark.parametrize(
    "installation",
    [
        pytest.param(1, id="heating-only"),
        pytest.param(2, id="instantaneous-sanitary-not-storage"),
        pytest.param(3, id="storage-thermostat"),
        pytest.param(4, id="storage-probe"),
        pytest.param(5, id="buffer-thermostat"),
        pytest.param(6, id="buffer-probe"),
    ],
)
async def test_m2_installation_table_separates_storage_and_buffer(
    hass, entry, coordinator, water_stove, installation
):
    """Use newer installations, without treating instantaneous sanitary water as storage."""
    if water_stove.model_generation is StoveGeneration.M1:
        pytest.skip("This scenario exercises the newer installation table.")
    # 1. All three targets remain advertised as the installed plumbing changes.
    water_stove.State.conf_imp = installation
    water_stove.State.temp_bollitore = 35

    # 2. Discover the circuits for this installation number.
    circuits = await discover_water_heaters(hass, entry)

    # 3. Heating remains; only the matching tank is exposed.
    expected = {"heating_water"}
    if installation in {3, 4}:  # Storage thermostat/probe layouts.
        expected.add("domestic_hot_water")
        storage = circuits["domestic_hot_water"]
        # Layout 4 has a storage probe; layout 3 has only a thermostat.
        expected_storage_reading = 35 if installation == 4 else None
        assert storage.native_current_temperature == expected_storage_reading
    if installation in {5, 6}:  # Buffer thermostat/probe layouts.
        expected.add("buffer_tank")
        buffer = circuits["buffer_tank"]
        expected_buffer_reading = 42 if installation == 6 else None  # 6: buffer probe.
        assert buffer.native_current_temperature == expected_buffer_reading
    assert set(circuits) == expected


async def test_m1_probe_inputs_are_independent_of_installation_number(
    hass, entry, coordinator, water_stove
):
    """Keep older probe-controlled tanks working even when installation is minus one."""
    if water_stove.model_generation is not StoveGeneration.M1:
        pytest.skip("This scenario exercises older probe inputs.")
    # 1. The older stove has two tank probes and no newer installation number.
    water_stove.State.ingr_ntc3 = 0  # M1 storage temperature probe.
    water_stove.State.temp_bollitore = 35

    # 2. Discover and then switch the storage input to an external thermostat.
    circuits = await discover_water_heaters(hass, entry)
    assert set(circuits) == {"heating_water", "domestic_hot_water", "buffer_tank"}
    storage = circuits["domestic_hot_water"]
    assert storage.native_current_temperature == 35
    water_stove.State.ingr_ntc3 = 1  # M1 storage thermostat, not a temperature probe.
    storage._handle_coordinator_update_internal()

    # 3. Keep its advertised target, without presenting thermostat flags as degrees.
    assert storage.available
    assert storage.native_current_temperature is None
    assert storage.native_target_temperature == 50
    assert storage.min_temp == 10
    assert storage.max_temp == 60


@pytest.mark.parametrize(
    "invalid",
    [
        pytest.param(None, id="missing-configuration"),
        pytest.param(-1, id="no-installation-number"),
        pytest.param(255, id="disconnected-m1-input-or-invalid-m2-layout"),
        pytest.param(7, id="unsupported-configuration"),
        pytest.param(True, id="boolean-not-numeric-code"),
        pytest.param("6", id="text-not-numeric-code"),
    ],
)
async def test_missing_or_invalid_installation_never_leaves_buffer_writable(
    hass, entry, coordinator, water_stove, controller, invalid
):
    """Withdraw a removed tank instead of retaining a stale enabled flag."""
    # 1. The buffer starts installed and available.
    circuits = await discover_water_heaters(hass, entry)
    buffer = circuits["buffer_tank"]
    field = (
        "ingr_ntc2"
        if water_stove.model_generation is StoveGeneration.M1
        else "conf_imp"
    )

    # 2. A later update supplies missing, disconnected or malformed installation data.
    setattr(water_stove.State, field, invalid)
    buffer._handle_coordinator_update_internal()
    controller.activate_program_with_commands_for_stove.reset_mock()

    # 3. Clear stale readings and reject writes before dispatching any command.
    assert not buffer.available
    assert buffer.native_current_temperature is None
    assert buffer.native_target_temperature is None
    assert buffer.supported_features == WaterHeaterEntityFeature(0)
    with pytest.raises(ServiceValidationError):
        await buffer.async_set_temperature(temperature=60)
    controller.activate_program_with_commands_for_stove.assert_not_awaited()
    assert "buffer_tank" not in await discover_water_heaters(hass, entry)


@pytest.mark.parametrize(
    "reading,expected",
    [(0, 0), (None, None), (255, None), (True, None), (float("nan"), None)],
)
async def test_missing_water_reading_does_not_replace_the_target(
    hass, entry, coordinator, water_stove, reading, expected
):
    """Keep zero readings while rejecting absent probes, flags and nonfinite temperatures."""
    # 1. Heating has a known target independent of its measured water temperature.
    circuits = await discover_water_heaters(hass, entry)
    heating = circuits["heating_water"]

    # 2. Refresh after one measurement changes.
    water_stove.State.temp_caldaia = reading
    with patch.object(heating, "async_write_ha_state") as publish:
        heating._handle_coordinator_update()
        publish.assert_called_once()

    # 3. Only the measured temperature changes; the target remains intact.
    assert heating.native_current_temperature == expected
    assert heating.native_target_temperature == 60


@pytest.mark.parametrize("target", [49, 81, 60.5, None, True, float("inf")])
async def test_invalid_temperature_never_sends_a_truncated_command(
    hass, entry, coordinator, water_stove, controller, target
):
    """Reject out-of-range, fractional and malformed targets rather than changing their meaning."""
    # 1. The heating control advertises whole degrees from 50 to 80.
    circuits = await discover_water_heaters(hass, entry)
    controller.activate_program_with_commands_for_stove.reset_mock()

    # 2. Attempt a target outside that contract.
    with pytest.raises(ServiceValidationError):
        await circuits["heating_water"].async_set_temperature(temperature=target)

    # 3. Neither a command nor a success refresh is emitted.
    controller.activate_program_with_commands_for_stove.assert_not_awaited()
    coordinator.update_data_after_set.assert_not_awaited()


@pytest.mark.parametrize(
    "field,value",
    [
        ("enabled", False),
        ("visible", False),
        ("min", None),
        ("min", {}),
        ("min", True),
        ("max", "nan"),
        ("max", "broken"),
        ("max", "40"),
        ("sensor_id", None),
        ("sensor_id", True),
        ("type", ControlValueType.STRING.value),
    ],
)
async def test_unusable_command_metadata_keeps_supported_readings_read_only(
    hass, entry, coordinator, water_stove, controller, field, value
):
    """Keep measured water visible when the advertised command cannot safely be used."""
    # 1. Discover heating with a valid measured temperature.
    circuits = await discover_water_heaters(hass, entry)
    heating = circuits["heating_water"]

    # 2. The model withdraws permission or loses valid command metadata.
    control = matched_water_control(water_stove)
    setattr(control, field, value)
    heating._handle_coordinator_update_internal()
    controller.activate_program_with_commands_for_stove.reset_mock()

    # 3. Retain readings but expose no writable-temperature feature.
    assert heating.native_current_temperature == 22
    assert heating.supported_features == WaterHeaterEntityFeature(0)
    with pytest.raises(ServiceValidationError):
        await heating.async_set_temperature(temperature=60)
    controller.activate_program_with_commands_for_stove.assert_not_awaited()
    rediscovered = await discover_water_heaters(hass, entry)
    assert rediscovered["heating_water"].supported_features == WaterHeaterEntityFeature(
        0
    )


async def test_m2_live_heating_limit_and_cloud_failure_are_respected(
    hass, entry, coordinator, water_stove, controller
):
    """Apply the newer live heating cap and never report a failed command as successful."""
    if water_stove.model_generation is StoveGeneration.M1:
        pytest.skip("Only newer stoves use the live heating-flow cap.")
    # 1. The model allows 80 degrees, but the live heating-flow limit is lower.
    water_stove.State.temp_max_mand = 65
    circuits = await discover_water_heaters(hass, entry)
    heating = circuits["heating_water"]
    assert heating.max_temp == 65

    # 2. Reject an excessive target, then encounter a Cloud failure at a valid target.
    with pytest.raises(ServiceValidationError):
        await heating.async_set_temperature(temperature=70)
    water_stove.State.temp_max_mand = 55
    with pytest.raises(ServiceValidationError):
        await heating.async_set_temperature(temperature=60)
    water_stove.State.temp_max_mand = 65
    controller.activate_program_with_commands_for_stove.side_effect = (
        MaestroConnectionException("Cloud response lost")
    )
    with pytest.raises(HomeAssistantError):
        await heating.async_set_temperature(temperature=60)

    # 3. A failed command must not schedule a success refresh.
    coordinator.update_data_after_set.assert_not_awaited()


async def test_air_models_do_not_gain_water_heaters_from_payload_fields(
    hass, entry, coordinator, water_stove
):
    """Require a Hydro model instead of guessing from target fields on an air stove."""
    # 1. Water fields and command groups remain present, but the model is an air stove.
    water_stove.Model.model_name = "Air Stove"

    # 2. Run ordinary catalogue discovery.
    circuits = await discover_water_heaters(hass, entry)

    # 3. No water circuit is created from field presence alone.
    assert circuits == {}


@pytest.mark.parametrize("failed_link", ["coordinator", "cloud", "stove"])
async def test_water_heaters_require_every_communication_link(
    hass, entry, coordinator, water_stove, failed_link
):
    """Do not accept targets when Home Assistant, the Cloud or the stove is disconnected."""
    # 1. An installed circuit initially has a working Cloud connection.
    circuits = await discover_water_heaters(hass, entry)
    heating = circuits["heating_water"]
    assert heating.available

    # 2. Break one communication link without altering its installation.
    if failed_link == "coordinator":
        coordinator.last_update_success = False
    elif failed_link == "cloud":
        water_stove._cloud_provider._is_cloud_connected = False
    else:
        water_stove._cloud_provider._is_stove_connected = False

    # 3. Its temperature service becomes unavailable regardless of the failed link.
    assert not heating.available
    with pytest.raises(ServiceValidationError):
        await heating.async_set_temperature(temperature=60)


async def test_double_control_preserves_fractional_targets_and_state_readings(
    hass, entry, coordinator, water_stove, controller
):
    """Keep a supported decimal target, without falling back to a conflicting status reply."""
    # 1. Heating explicitly advertises decimal commands; Status holds stale readings.
    circuits = await discover_water_heaters(hass, entry)
    heating = circuits["heating_water"]
    matched_water_control(water_stove).type = ControlValueType.DOUBLE.value
    water_stove.State.temp_caldaia = None
    water_stove.State.set_cald = 0
    water_stove.Status.temp_caldaia = 80
    water_stove.Status.set_cald = 80
    heating._handle_coordinator_update_internal()
    assert heating.native_current_temperature is None
    assert heating.native_target_temperature == 0
    component = EntityComponent(logging.getLogger(__name__), "water_heater", hass)
    await component.async_add_entities([heating])
    published = hass.states.get(heating.entity_id)
    if water_stove.model_generation is StoveGeneration.M1:
        assert "target_temp_step" not in published.attributes
        assert heating.target_temperature_step is None
    else:
        assert published.attributes["target_temp_step"] == 0.1
        assert heating.target_temperature_step == 0.1

    # 2. Send a decimal target without forcing it onto the UI adjustment grid.
    await heating.async_set_temperature(temperature=60.25)

    # 3. Preserve its decimal value instead of truncating it.
    commands = controller.activate_program_with_commands_for_stove.await_args.args[4]
    assert commands[0].Value == 60.25
    assert type(commands[0].Value) is float


@pytest.mark.parametrize(
    "circuit,target_field,whole_target",
    [
        ("heating_water", "set_cald", 60),
        ("domestic_hot_water", "set_boiler", 58),
        ("buffer_tank", "set_puffer", 60),
    ],
)
@pytest.mark.parametrize(
    "command_type", [ControlValueType.INT, ControlValueType.DOUBLE]
)
async def test_published_target_steps_respect_generation_and_command_precision(
    hass,
    entry,
    coordinator,
    water_stove,
    controller,
    circuit,
    target_field,
    whole_target,
    command_type,
):
    """Show newer decimal controls in tenths without changing integer or older controls."""
    # 1. Install the selected circuit and retain its model's numeric command type.
    is_m1 = water_stove.model_generation is StoveGeneration.M1
    if is_m1:
        water_stove.State.ingr_ntc3 = 0  # M1 storage temperature probe.
    elif circuit == "domestic_hot_water":
        water_stove.State.conf_imp = 4  # M2 storage probe installation.
    circuits = await discover_water_heaters(hass, entry)
    water_entity = circuits[circuit]
    matched_water_control(water_stove, target_field).type = command_type.value
    display_target = (
        whole_target + 0.6 if command_type is ControlValueType.DOUBLE else whole_target
    )
    setattr(water_stove.State, target_field, display_target)
    water_entity._handle_coordinator_update_internal()

    # 2. Read the actual HA target and adjustment capability.
    component = EntityComponent(logging.getLogger(__name__), "water_heater", hass)
    await component.async_add_entities([water_entity])
    published = hass.states.get(water_entity.entity_id)
    assert published.attributes["temperature"] == display_target
    if command_type is ControlValueType.INT:
        assert published.attributes["target_temp_step"] == 1
    elif is_m1:
        assert "target_temp_step" not in published.attributes
    else:
        assert published.attributes["target_temp_step"] == 0.1

    # 3. UI increments must not quantize otherwise valid decimal commands.
    requested_target = (
        whole_target + 0.25 if command_type is ControlValueType.DOUBLE else whole_target
    )
    await water_entity.async_set_temperature(temperature=requested_target)
    commands = controller.activate_program_with_commands_for_stove.await_args.args[4]
    assert commands[0].Value == requested_target
    expected_type = float if command_type is ControlValueType.DOUBLE else int
    assert type(commands[0].Value) is expected_type


async def test_real_state_reply_supplies_the_heating_limit(
    hass, entry, coordinator, water_stove
):
    """Read the live heating cap from the selected Cloud reply, not just a test attribute."""
    if water_stove.model_generation is StoveGeneration.M1:
        pytest.skip("Only newer stoves use the live heating-flow cap.")
    # 1. Parse a heating-only installation (conf_imp 1) with its live heating limit.
    water_stove._cloud_provider._state = State(
        {"conf_imp": 1, "temp_caldaia": 22, "set_cald": 60, "temp_max_mand": 65}
    )

    # 2. Discover heating using that parsed cached response.
    circuits = await discover_water_heaters(hass, entry)

    # 3. The live cap narrows the model's advertised maximum.
    assert circuits["heating_water"].max_temp == 65
