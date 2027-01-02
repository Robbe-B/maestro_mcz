"""Swap register-level BLE controllers without interpreting any stove features."""

import json
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, Mock, create_autospec, patch

import pytest
from bleak.backends.device import BLEDevice
from bleak.exc import BleakError

from custom_components.maestro_mcz.maestro.ble import binding_types
from custom_components.maestro_mcz.maestro.ble import feature_bindings as ble_bindings
from custom_components.maestro_mcz.maestro.ble.binding_types import BleReadingBinding
from custom_components.maestro_mcz.maestro.ble.ble_client import (
    MczBleClient,
    MczBleConnectionError,
)
from custom_components.maestro_mcz.maestro.ble.controller.controller import (
    MaestroBleController,
)
from custom_components.maestro_mcz.maestro.ble.controller.controller_interface import (
    BleRegisterValues,
    MaestroBleControllerInterface,
)
from custom_components.maestro_mcz.maestro.ble.controller.mocked_controller import (
    MockedBleController,
    MockedBleControllerInactiveError,
    MockedBleRegistersMissingError,
    parse_mocked_diagnostics,
)
from custom_components.maestro_mcz.maestro.ble.data import BleData
from custom_components.maestro_mcz.maestro.ble.operations import (
    readings as ble_readings,
)
from custom_components.maestro_mcz.maestro.ble.operations.readings import BleReading
from custom_components.maestro_mcz.maestro.connection import async_release_transport
from custom_components.maestro_mcz.maestro.features.identity import StoveIdentity
from custom_components.maestro_mcz.maestro.features.types import (
    FeatureDefinition,
    ValueKind,
)


@pytest.mark.parametrize(
    "words,ignitions,hours",
    [
        ((0, 0), 0, 0),
        ((59, 0), 59, 0),
        ((60, 0), 60, 1),
        ((1, 1), 65537, 1092),
        ((0x5678, 0x1234), 305419896, 5090331),
        ((0xFFFF, 0x7FFF), 2147483647, 35791394),
        ((0, 0x8000), 2147483648, 35791394),
        ((0xFFFF, 0xFFFF), 4294967295, 71582788),
    ],
)
def test_lifetime_counters_decode_low_word_first_minutes(words, ignitions, hours):
    """Lifetime counts and every power bucket must retain zero and unsigned high bits in the right units."""
    # 1. Give each lifetime reading its own complete captured two-word span.
    captured = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    bindings = tuple(
        binding
        for binding in ble_bindings.SENSOR_READINGS
        if 820 <= binding.address <= 832
    )
    data = BleData(
        tuple(
            BleRegisterValues(binding.address, words, captured, "live")
            for binding in bindings
        )
    )

    # 2. Decode the existing bindings without a controller or request interface.
    decoded = [data.read(binding) for binding in bindings]

    # 3. Ignitions are unscaled; independent total and power minutes become whole hours.
    assert decoded == [ignitions, hours, hours, hours, hours, hours, hours]
    assert all(block.captured_at == captured for block in data.registers)


@pytest.mark.parametrize(
    "words,expected",
    [
        ((0, 0), 0),
        ((59, 0), 0),
        ((61, 0), 1),
        ((0xFFFF, 0xFFFF), 0),
        ((0xFFC5, 0xFFFF), 0),
        ((0xFFC4, 0xFFFF), -1),
        ((0xFFC3, 0xFFFF), -1),
        ((0xFFFF, 0x7FFF), 35791394),
        ((0, 0x8000), -35791394),
    ],
)
def test_maintenance_preserves_signed_overdue_hours(words, expected):
    """The countdown must keep overdue hours negative and truncate partial hours toward zero."""
    # 1. Supply signed remaining minutes, including both signed boundaries.
    captured = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    data = BleData((BleRegisterValues(846, words, captured, "live"),))

    # 2. Read the declared countdown without treating it as a lifetime counter.
    maintenance = data.read(ble_bindings.NEXT_MAINTENANCE)

    # 3. Negative values are neither clamped nor rounded down to an extra overdue hour.
    assert maintenance == expected


@pytest.mark.parametrize(
    "binding",
    tuple(
        binding for binding in ble_bindings.SENSOR_READINGS if binding.word_count == 2
    ),
)
@pytest.mark.parametrize(
    "capture", ["live", "stale", "mocked", "head", "tail", "split"]
)
def test_counters_require_complete_current_live_spans(binding, capture):
    """Fresh neighboring measurements cannot make stale, replayed or incomplete counters available."""
    # 1. The Live values block is fresh, but the counter's own span may not be usable.
    now = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    captured = now - timedelta(seconds=31) if capture == "stale" else now
    origin = "mocked_diagnostics" if capture == "mocked" else "live"
    if capture == "head":
        blocks = (BleRegisterValues(binding.address + 1, (1,), captured, origin),)
    elif capture == "tail":
        blocks = (BleRegisterValues(binding.address, (60,), captured, origin),)
    elif capture == "split":
        blocks = (
            BleRegisterValues(binding.address, (60,), captured, origin),
            BleRegisterValues(binding.address + 1, (1,), captured, origin),
        )
    else:
        blocks = (BleRegisterValues(binding.address, (60, 1), captured, origin),)
    data = BleData((*blocks, BleRegisterValues(700, (0,) * 30, now, "live")))
    reading = BleReading(binding, lambda: True)
    reading.data = data

    # 2. Observe the cached reading at the fixed sample time; no ranges are joined.
    with patch.object(ble_readings, "datetime") as clock:
        clock.now.return_value = now
        available = reading.available
        value = reading.value

    # 3. Only a complete, fresh live capture can supply the entity value.
    assert available is (capture == "live")
    assert (value is not None) is (capture == "live")
    assert data.registers[:-1] == blocks


@pytest.fixture
def mocked_identity():
    """Identify the physical stove independently of the diagnostics recording."""
    return StoveIdentity("SERIAL-001", "Sample stove", "Synthetic stove")


@pytest.fixture
def mocked_payload():
    """Represent synthetic decoded register words, not captured BLE packets or feature values."""
    return {
        "format": "maestro_ble_registers",
        "version": 1,
        "identity": {"unique_code": "SERIAL-001", "serial_number": "RECORDED-001"},
        "captured_at": "2026-01-02T03:04:05+00:00",
        "registers": [
            {"address": 0x1000, "values": [0, 0x1234, 0xFFFF]},
            {"address": 0x1003, "values": [0xABCD]},
        ],
        "raw_evidence": ["ffff", "0000"],
    }


@pytest.fixture
def organized_payload(mocked_payload):
    """Keep the same private recording in the organized, transport-separated report."""
    snapshot = {
        "captured_at": mocked_payload["captured_at"],
        "registers": [
            {
                **block,
                "captured_at": mocked_payload["captured_at"],
                "origin": "live",
            }
            for block in deepcopy(mocked_payload["registers"])
        ],
        "state": {"room_temperature": None},
    }
    return {
        "schema_version": 1,
        "captured_at": mocked_payload["captured_at"],
        "configuration": {"entry": {}, "options": {}},
        "devices": {
            "Sample stove": {
                "identity": {
                    **mocked_payload["identity"],
                    "name": "Sample stove",
                    "model_name": "Synthetic stove",
                },
                "model": {
                    "model_id": None,
                    "sensor_set_type_id": None,
                    "definition": None,
                },
                "connection": {},
                "cloud": None,
                "ble": {
                    "connection": {"configured": True, "connected": True},
                    "snapshot": snapshot,
                },
            }
        },
    }


@pytest.mark.parametrize("wrapped", [False, True])
async def test_old_and_organized_ble_recordings_replay_the_same_words(
    mocked_payload, organized_payload, mocked_identity, wrapped
):
    """Older explanatory fields must not prevent replay of the same words and capture times."""
    # 1. Old and new files contain the same actual register words.
    old_recording = parse_mocked_diagnostics(mocked_payload, identity=mocked_identity)
    organized_payload["devices"]["Sample stove"]["connection"] = {
        "provisional_rules": {"ble_source_validity": "Historical source note."}
    }
    payload = {"data": organized_payload} if wrapped else organized_payload
    new_recording = parse_mocked_diagnostics(payload, identity=mocked_identity)
    old_controller = MockedBleController(old_recording)
    new_controller = MockedBleController(new_recording)
    await old_controller.async_start()
    await new_controller.async_start()

    # 2. Read across a block boundary, not just from the first recorded address.
    old_range = await old_controller.read_registers(0x1002, 2)
    new_range = await new_controller.read_registers(0x1002, 2)

    # 3. Replay preserves values and provenance, while ignoring recorded connection claims.
    assert new_range == old_range
    assert new_range.values == (0xFFFF, 0xABCD)
    assert new_range.origin == "mocked_diagnostics"
    assert not new_controller.is_connected
    assert new_recording.recorded_serial == old_recording.recorded_serial
    await old_controller.async_stop()
    await new_controller.async_stop()


async def test_organized_ble_replay_keeps_each_blocks_original_capture_time(
    organized_payload, mocked_identity
):
    """Combining saved ranges must not make older words look newly collected."""
    # 1. Adjacent blocks were collected at different times.
    snapshot = organized_payload["devices"]["Sample stove"]["ble"]["snapshot"]
    older_time = "2026-01-02T03:04:04+00:00"
    snapshot["registers"][0]["captured_at"] = older_time
    recording = parse_mocked_diagnostics(organized_payload, identity=mocked_identity)
    controller = MockedBleController(recording)
    await controller.async_start()

    # 2. Request the newer block alone, then a range spanning both capture times.
    newer = await controller.read_registers(0x1003, 1)
    combined = await controller.read_registers(0x1002, 2)

    # 3. Only the newer-only range gets the newer timestamp.
    assert newer.captured_at == recording.captured_at
    assert combined.captured_at == datetime.fromisoformat(older_time)
    assert recording.registers[0].captured_at == combined.captured_at
    await controller.async_stop()


@pytest.mark.parametrize(
    "corruption",
    [
        "future_version",
        "redacted_identity",
        "redacted_serial",
        "missing_snapshot",
        "missing_capture",
        "future_capture",
        "invalid_origin",
        "redacted_words",
        "duplicate_identity",
    ],
)
def test_organized_ble_replay_rejects_unverifiable_or_malformed_evidence(
    organized_payload, mocked_identity, corruption
):
    """Redaction and malformed recordings must produce errors, never replacement identities or words."""
    # 1. A report is incomplete, ambiguous or unsafe to associate with this stove.
    device = organized_payload["devices"]["Sample stove"]
    snapshot = device["ble"]["snapshot"]
    if corruption == "future_version":
        organized_payload["schema_version"] = 2
    elif corruption == "redacted_identity":
        device["identity"]["unique_code"] = "**REDACTED**"
    elif corruption == "redacted_serial":
        device["identity"]["serial_number"] = "**REDACTED**"
    elif corruption == "missing_snapshot":
        device["ble"]["snapshot"] = None
    elif corruption == "missing_capture":
        del snapshot["registers"][0]["captured_at"]
    elif corruption == "future_capture":
        snapshot["registers"][0]["captured_at"] = "2026-01-02T03:04:06+00:00"
    elif corruption == "invalid_origin":
        snapshot["registers"][0]["origin"] = "assumed_live"
    elif corruption == "redacted_words":
        snapshot["registers"][0]["values"] = "**REDACTED**"
    else:
        organized_payload["devices"]["Duplicate stove"] = deepcopy(device)

    # 2. Load it against the independently supplied physical identity.
    with pytest.raises(ValueError):
        parse_mocked_diagnostics(organized_payload, identity=mocked_identity)
    # 3. No substitute data or apparently verified connection is created.


@pytest.mark.parametrize("organized", [False, True])
@pytest.mark.parametrize("bulk", [False, True])
async def test_temperature_replay_supports_old_single_word_and_status_blocks(
    mocked_payload, organized_payload, mocked_identity, organized, bulk
):
    """Old single-word recordings and new batches replay temperature at its exact offset."""
    # 1. Either supported file shape contains an actual single word or a full batch.
    words = list(range(67)) if bulk else [0xFFE0]
    if bulk:
        words[6] = 0xFFE0
    block = {
        "address": 800 if bulk else 806,
        "values": words,
        "captured_at": mocked_payload["captured_at"],
        "origin": "live",
    }
    if organized:
        payload = organized_payload
        payload["devices"]["Sample stove"]["ble"]["snapshot"]["registers"] = [block]
    else:
        payload = mocked_payload
        payload["registers"] = [block]
    recording = parse_mocked_diagnostics(payload, identity=mocked_identity)
    controller = MockedBleController(recording)
    await controller.async_start()

    # 2. Read the temperature subrange, not an assumed first word.
    temperature = await controller.read_registers(806, 1)

    # 3. Capture time and signed decoding remain unchanged in both generations.
    assert temperature.values == (0xFFE0,)
    assert temperature.captured_at == datetime.fromisoformat(block["captured_at"])
    assert BleData((temperature,)).read(ble_bindings.ROOM_TEMPERATURE) == -3.2
    assert not controller.is_connected
    if bulk:
        complete = await controller.read_registers(800, 67)
        assert complete.values == tuple(words)
        tail = await controller.read_registers(864, 3)
        assert tail.values == tuple(words[64:])
    await controller.async_stop()


def test_current_state_decodes_all_confirmed_values(
    ble_current_state_case, monkeypatch, caplog
):
    """Keep every packed-code and precedence case without repeating HA setup for decoder decisions."""
    # 1. One complete capture contains the actual phase, category and alarm words.
    monkeypatch.setattr(binding_types, "_WARNED_STATE_CODES", set())
    phase_word, alarm_word, alarm_code_word, expected = ble_current_state_case
    captured = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    registers = BleRegisterValues(
        800, (phase_word, 0xFFFF, alarm_word, alarm_code_word), captured, "live"
    )
    data = BleData((registers,))
    # 2. Repeat decoding the same evidence, including values that remain unknown.
    first = data.read(ble_bindings.CURRENT_STATE)
    repeated = data.read(ble_bindings.CURRENT_STATE)
    # 3. Display precedence never suppresses the independent alarm or repeats a warning.
    assert first == expected
    assert repeated == expected
    assert data.read(ble_bindings.ALARM) is (alarm_word & 0xFF == 4)
    warnings = [
        record
        for record in caplog.records
        if record.name == binding_types.__name__
        and "current state is unavailable" in record.message
    ]
    assert len(warnings) == (0 if expected is not None else 1)


async def test_current_state_replay_retains_span_and_original_capture(
    organized_payload, mocked_identity
):
    """Replayed Standby evidence preserves its original time, without claiming a fresh live state."""
    # 1. A recorded block says Standby, even though its phase says Off.
    snapshot = organized_payload["devices"]["Sample stove"]["ble"]["snapshot"]
    block = snapshot["registers"][0]
    words = [0] * 67
    words[:4] = [0, 0xFFFF, 2, 0]
    block["address"] = 800
    block["values"] = words
    recording = parse_mocked_diagnostics(organized_payload, identity=mocked_identity)
    controller = MockedBleController(recording)
    await controller.async_start()

    # 2. Read precisely the declaration's span using the existing replay controller.
    registers = await controller.read_registers(800, 4)
    data = BleData((registers,))
    reading = BleReading(ble_bindings.CURRENT_STATE, lambda: controller.is_connected)
    reading.data = data

    # 3. The decoder reuses the recorded bytes and time, but the HA-facing value is unavailable.
    assert registers.values == (0, 0xFFFF, 2, 0)
    assert registers.captured_at == datetime.fromisoformat(block["captured_at"])
    assert data.read(ble_bindings.CURRENT_STATE) == "standby"
    assert not reading.available
    assert reading.value is None
    await controller.async_stop()


async def test_exhaust_and_status_replay_preserve_independent_captures(
    organized_payload, mocked_identity
):
    """Recorded blocks retain their own ages and decoded diagnostics without claiming live data."""
    # 1. The recording holds an older exhaust sample and a separate status capture.
    snapshot = organized_payload["devices"]["Sample stove"]["ble"]["snapshot"]
    status_time = "2026-01-02T03:04:05+00:00"
    exhaust_time = "2026-01-02T03:03:55+00:00"
    live_words = list(range(30))
    live_words[5] = 380
    live_words[9] = 1823
    live_words[19] = 2
    live_words[22] = 1800
    snapshot["registers"] = [
        {
            "address": 800,
            "values": [0] * 67,
            "captured_at": status_time,
            "origin": "live",
        },
        {
            "address": 700,
            "values": live_words,
            "captured_at": exhaust_time,
            "origin": "live",
        },
    ]
    recording = parse_mocked_diagnostics(organized_payload, identity=mocked_identity)
    controller = MockedBleController(recording)
    await controller.async_start()

    # 2. Replay both requested spans using the ordinary controller interface.
    status = await controller.read_registers(800, 67)
    exhaust = await controller.read_registers(700, 30)
    reading = BleReading(ble_bindings.EXHAUST_TEMPERATURE, lambda: True)
    reading.data = controller.data

    # 3. Decoded diagnostics survive, but the newer status cannot refresh the old exhaust.
    assert status.captured_at == datetime.fromisoformat(status_time)
    assert exhaust.captured_at == datetime.fromisoformat(exhaust_time)
    assert exhaust.values == tuple(live_words)
    assert controller.data.block_for(709) is not None
    assert controller.data.read(ble_bindings.EXHAUST_TEMPERATURE) == 182.3
    for binding, expected in (
        (ble_bindings.BOARD_TEMPERATURE, 38.0),
        (ble_bindings.TRANSPORT_SCREW_SPEED, 2),
        (ble_bindings.EXHAUST_FAN_SPEED, 1800),
    ):
        diagnostic = BleReading(binding, lambda: True)
        diagnostic.data = controller.data
        assert controller.data.read(binding) == expected
        assert controller.data.block_for(
            binding.address
        ).captured_at == datetime.fromisoformat(exhaust_time)
        assert not diagnostic.available
        assert diagnostic.value is None
    assert not reading.available
    assert reading.value is None
    assert not controller.is_connected
    await controller.async_stop()


@pytest.mark.parametrize("missing", ["head", "tail", "split"])
def test_current_state_requires_complete_coherent_alarm_and_phase_span(missing):
    """A phase alone cannot stand in for the complete evidence needed to exclude an alarm."""
    # 1. The capture is missing one end or contains separately captured fragments.
    captured = datetime.now(UTC)
    if missing == "head":
        blocks = (BleRegisterValues(801, (0xFFFF, 0, 0), captured, "live"),)
    elif missing == "tail":
        blocks = (BleRegisterValues(800, (2, 0xFFFF, 4), captured, "live"),)
    else:
        blocks = (
            BleRegisterValues(800, (2, 0xFFFF), captured, "live"),
            BleRegisterValues(802, (4, 1), captured, "live"),
        )
    data = BleData(blocks)
    reading = BleReading(ble_bindings.CURRENT_STATE, lambda: True)
    reading.data = data

    # 2. Read and check availability without stitching captures or filling missing words.
    decoded = data.read(ble_bindings.CURRENT_STATE)

    # 3. Both cached decoding and the live operation reject the incomplete span.
    assert decoded is None
    assert not reading.available
    assert reading.value is None
    assert data.registers == blocks


@pytest.mark.parametrize(
    "words,expected",
    [
        ((324, 365), (324, 365)),
        ((0, 0), (0, 0)),
        ((0xFFFF, 0x8000), (-1, -32768)),
        ((0x7FFF, 0x8001), (32767, -32767)),
    ],
)
def test_combustion_air_reads_independent_unscaled_signed_words(words, expected):
    """The two app values must retain zero and signed boundaries without using the Pascal field."""
    # 1. One Live values capture has a different Pascal reading beside actual and target.
    captured = datetime.now(UTC)
    live_words = [0] * 30
    live_words[12:15] = [999, *words]
    data = BleData((BleRegisterValues(700, tuple(live_words), captured, "live"),))

    # 2. Read the ordinary bindings without a request interface or physical connection.
    actual = BleReading(ble_bindings.COMBUSTION_AIR, lambda: True)
    target = BleReading(ble_bindings.COMBUSTION_AIR_TARGET, lambda: True)
    actual.data = target.data = data

    # 3. Actual and target remain distinct, unitless, and unscaled in live and cached decoding.
    assert actual.available
    assert target.available
    assert actual.value == expected[0]
    assert target.value == expected[1]
    assert data.read(ble_bindings.COMBUSTION_AIR) == expected[0]
    assert data.read(ble_bindings.COMBUSTION_AIR_TARGET) == expected[1]
    assert actual.definition.unit is None
    assert target.definition.unit is None


@pytest.mark.parametrize(
    "address,words,expected",
    [
        (712, (999,), (None, None)),
        (713, (324,), (324, None)),
        (714, (365,), (None, 365)),
    ],
)
def test_combustion_air_requires_its_own_captured_word(address, words, expected):
    """A missing value must not borrow its target, actual value or neighboring Pascal reading."""
    # 1. Retained evidence contains only one of the three neighboring words.
    captured = datetime.now(UTC)
    data = BleData((BleRegisterValues(address, words, captured, "live"),))

    # 2. Both operations inspect the same incomplete cached evidence.
    actual = BleReading(ble_bindings.COMBUSTION_AIR, lambda: True)
    target = BleReading(ble_bindings.COMBUSTION_AIR_TARGET, lambda: True)
    actual.data = target.data = data

    # 3. Each reading requires its own word, and neither fabricates a missing zero.
    assert actual.value == expected[0]
    assert target.value == expected[1]
    assert actual.available is (expected[0] is not None)
    assert target.available is (expected[1] is not None)


@pytest.mark.parametrize(
    "unusable", ["stale", "future", "mocked", "disconnected", "invalidated"]
)
def test_combustion_air_rejects_unusable_live_evidence(unusable):
    """Recorded or expired words must not keep either combustion sensor live after ownership loss."""
    # 1. Both sensors have a complete live capture at a fixed synthetic time.
    now = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    connected = Mock(return_value=True)
    actual = BleReading(ble_bindings.COMBUSTION_AIR, connected)
    target = BleReading(ble_bindings.COMBUSTION_AIR_TARGET, connected)
    data = BleData((BleRegisterValues(713, (324, 365), now, "live"),))
    actual.data = target.data = data
    with patch.object(ble_readings, "datetime") as clock:
        clock.now.return_value = now
        assert actual.value == 324
        assert target.value == 365

        # 2. The next capture or connection is no longer usable.
        captured = now + timedelta(
            seconds=-31 if unusable == "stale" else 1 if unusable == "future" else 0
        )
        origin = "mocked_diagnostics" if unusable == "mocked" else "live"
        data = BleData((BleRegisterValues(713, (324, 365), captured, origin),))
        actual.data = target.data = data
        if unusable == "disconnected":
            connected.return_value = False
        elif unusable == "invalidated":
            actual.invalidate()
            target.invalidate()

        # 3. Neither sensor retains a success-shaped value after its evidence is withdrawn.
        assert not actual.available
        assert not target.available
        assert actual.value is None
        assert target.value is None


@pytest.mark.parametrize(
    "word,expected",
    [(0x0304, 3), (0x0004, 0), (0x0500, 5), (0x8001, 128), (0xFFFF, 255)],
)
def test_power_level_reads_only_the_active_high_byte(word, expected):
    """Read the app's active power independently of alarm type and Manual power, preserving zero and the unsigned byte."""
    # 1. A complete Status batch has an alarm byte and a different requested level.
    captured = datetime.now(UTC)
    words = [0] * 67
    words[3] = word
    data = BleData(
        (
            BleRegisterValues(800, tuple(words), captured, "live"),
            BleRegisterValues(1003, (2,), captured, "live"),
        )
    )
    connected = Mock(return_value=True)
    power = BleReading(ble_bindings.POWER_LEVEL, connected)
    power.data = data

    # 2. Existing cached decoding exposes the high byte without scaling or commands.
    assert power.available
    assert power.value == expected
    assert data.read(ble_bindings.POWER_LEVEL) == expected
    assert power.definition.key == "power_level"
    assert power.definition.unit is None

    # 3. Loss of connection withdraws the observation rather than guessing zero.
    connected.return_value = False
    assert not power.available
    assert power.value is None


@pytest.mark.parametrize(
    "capture", ["missing", "stale", "future", "mocked", "invalidated"]
)
def test_power_level_requires_its_own_current_live_capture(capture):
    """Neighboring readings and retained recordings cannot make an absent or expired power observation live."""
    # 1. The exact power word is missing or lacks usable live evidence.
    now = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    captured = now + timedelta(
        seconds=-31 if capture == "stale" else 1 if capture == "future" else 0
    )
    origin = "mocked_diagnostics" if capture == "mocked" else "live"
    address = 802 if capture == "missing" else 803
    reading = BleReading(ble_bindings.POWER_LEVEL, lambda: True)
    reading.data = BleData(
        (
            BleRegisterValues(address, (0x0304,), captured, origin),
            BleRegisterValues(1003, (2,), now, "live"),
        )
    )
    if capture == "invalidated":
        reading.invalidate()

    # 2. Read through the ordinary freshness and ownership contract.
    with patch.object(ble_readings, "datetime") as clock:
        clock.now.return_value = now
        available = reading.available
        value = reading.value

    # 3. No unavailable capture is replaced by an adjacent word or Manual setting.
    assert not available
    assert value is None


@pytest.mark.parametrize("targets", [(2800, 1500), (0, 0), (0x8000, 0xFFFF)])
def test_motor_speed_targets_read_unscaled_unsigned_rpm(targets):
    """Requested speeds must stay separate from actual speeds and motor outputs, including high bits."""
    # 1. One live capture contains different requested, actual and output values.
    captured = datetime.now(UTC)
    words = [0] * 30
    exhaust_target, auger_target = targets
    words[18:24] = [auger_target, 1400, 45, exhaust_target, 2700, 65]
    data = BleData((BleRegisterValues(700, tuple(words), captured, "live"),))
    connected = Mock(return_value=True)
    exhaust = BleReading(ble_bindings.EXHAUST_FAN_SPEED_TARGET, connected)
    auger = BleReading(ble_bindings.TRANSPORT_SCREW_SPEED_TARGET, connected)
    exhaust.data = auger.data = data

    # 2. Read the exact target bindings without extra acquisition or a command interface.
    assert exhaust.available
    assert auger.available
    assert exhaust.value == exhaust_target
    assert auger.value == auger_target
    assert data.read(ble_bindings.EXHAUST_FAN_SPEED_TARGET) == exhaust_target
    assert data.read(ble_bindings.TRANSPORT_SCREW_SPEED_TARGET) == auger_target
    assert exhaust.definition.unit == "rpm"
    assert auger.definition.unit == "rpm"

    # 3. Retained words cannot keep a live reading after the owned connection is lost.
    connected.return_value = False
    assert not exhaust.available
    assert not auger.available
    assert exhaust.value is None
    assert auger.value is None


@pytest.mark.parametrize(
    "binding",
    [ble_bindings.EXHAUST_FAN_SPEED_TARGET, ble_bindings.TRANSPORT_SCREW_SPEED_TARGET],
)
@pytest.mark.parametrize("neighbor", [1, 2])
def test_motor_speed_targets_do_not_borrow_actual_or_output_words(binding, neighbor):
    """A missing target stays unavailable even when adjacent actual speed or motor output exists."""
    # 1. Only a neighboring actual-speed or output register was captured.
    captured = datetime.now(UTC)
    data = BleData(
        (BleRegisterValues(binding.address + neighbor, (1200,), captured, "live"),)
    )
    target = BleReading(binding, lambda: True)
    target.data = data

    # 2. Observe cached decoding and the ordinary live operation.
    decoded = data.read(binding)
    value = target.value

    # 3. The target does not invent a zero or select another register.
    assert decoded is None
    assert value is None
    assert not target.available


@pytest.mark.parametrize(
    ("temperature_word", "expected"), [(0, 0), (0xFFE0, -3.2), (321, 32.1)]
)
def test_generic_ble_readings_share_one_cached_batch(temperature_word, expected):
    """Different typed bindings reuse collected words without requesting hardware or inventing sensors."""
    # 1. One synthetic batch contains temperature and a test-only text value.
    words = list(range(67))
    words[6] = temperature_word
    captured = datetime.now(UTC)
    data = BleData((BleRegisterValues(800, tuple(words), captured, "live"),))
    text_binding = BleReadingBinding(
        feature=FeatureDefinition("synthetic_text", ValueKind.TEXT),
        address=808,
        word_count=1,
        decode=lambda words: f"{words[0]}",
        presentation_key="room_temperature",
    )
    temperature = BleReading(ble_bindings.ROOM_TEMPERATURE, lambda: True)
    text = BleReading(text_binding, lambda: True)
    temperature.data = text.data = data

    # 2. Read both bindings repeatedly from memory; neither owns a request interface.
    for _ in range(3):
        assert temperature.available
        assert temperature.value == expected
        assert text.available
        assert text.value == "8"

    # 3. Both refer to the same original capture, and diagnostics uses that decoder.
    assert temperature.data is text.data
    assert data.read(ble_bindings.ROOM_TEMPERATURE) == temperature.value
    assert data.registers[0].values == tuple(words)


@pytest.mark.parametrize(
    "binding",
    [
        ble_bindings.ROOM_TEMPERATURE,
        ble_bindings.EXHAUST_TEMPERATURE,
        ble_bindings.BOARD_TEMPERATURE,
        ble_bindings.TRANSPORT_SCREW_SPEED,
        ble_bindings.EXHAUST_FAN_SPEED,
        ble_bindings.EXHAUST_FAN_SPEED_TARGET,
        ble_bindings.TRANSPORT_SCREW_SPEED_TARGET,
        ble_bindings.COMBUSTION_AIR,
        ble_bindings.COMBUSTION_AIR_TARGET,
    ],
)
@pytest.mark.parametrize("offset_seconds", [-31, 1])
def test_generic_reading_uses_its_own_blocks_capture_time(binding, offset_seconds):
    """A newer adjacent capture must not make an older reading appear fresh."""
    # 1. Temperature is stale, while another block was captured just now.
    now = datetime.now(UTC)
    data = BleData(
        (
            BleRegisterValues(
                binding.address, (321,), now + timedelta(seconds=offset_seconds), "live"
            ),
            BleRegisterValues(808, (8,), now, "live"),
        )
    )
    temperature = BleReading(binding, lambda: True)
    temperature.data = data

    # 2. Read live availability independently of the batch's newest time.
    assert data.captured_at == max(block.captured_at for block in data.registers)

    # 3. Retained diagnostics can show the value, but the live reader cannot.
    expected = binding.decode((321,))
    assert data.read(binding) == expected
    assert not temperature.available
    assert temperature.value is None


@pytest.mark.parametrize("missing", ["head", "tail", "split"])
def test_multiword_binding_requires_its_complete_captured_span(missing):
    """A multiword value cannot invent missing words or combine independent captures."""
    # 1. A two-word test reading decodes only its exact slice inside a larger block.
    binding = BleReadingBinding(
        feature=FeatureDefinition("synthetic_multiword", ValueKind.NUMBER),
        address=808,
        word_count=2,
        decode=lambda words: (words[0] << 16) | words[1],
        presentation_key="room_temperature",
    )
    captured = datetime.now(UTC)
    complete = BleRegisterValues(807, (99, 1, 2, 88), captured, "live")
    reading = BleReading(binding, lambda: True)
    reading.data = BleData((complete,))
    assert reading.value == 65538

    # 2. The replacement capture omits one word or splits the span between blocks.
    blocks = (
        (BleRegisterValues(809, (2,), captured, "live"),)
        if missing == "head"
        else (BleRegisterValues(808, (1,), captured, "live"),)
        if missing == "tail"
        else (
            BleRegisterValues(808, (1,), captured, "live"),
            BleRegisterValues(809, (2,), captured, "live"),
        )
    )
    reading.data = BleData(blocks)

    # 3. Neither the live value nor retained decoding fabricates a complete span.
    assert not reading.available
    assert reading.value is None
    assert reading.data.read(binding) is None
    assert reading.data.block_for(binding.address, binding.word_count) is None


@pytest.mark.parametrize(
    ("address", "words", "expected"),
    [
        (804, (0, 0, 0xFFE0), -3.2),
        (806, (0,), 0),
        (806, (321,), 32.1),
        (807, (10,), None),
    ],
)
def test_ble_snapshot_decodes_only_the_confirmed_word_at_its_actual_offset(
    address, words, expected
):
    """A cached block supplies ambient temperature only when it actually contains the verified word."""
    # 1. A recorded batch can begin before the temperature word or omit it.
    captured_at = datetime.fromisoformat("2026-01-02T03:04:05+00:00")
    block = BleRegisterValues(address, words, captured_at, "mocked_diagnostics")

    # 2. Interpret the same cached data used by the BLE operation and diagnostics.
    data = BleData((block,))

    # 3. Signed scaling, zero and offsets survive without guessing another register.
    assert data.read(ble_bindings.ROOM_TEMPERATURE) == expected
    if expected is not None:
        assert data.block_for(ble_bindings.ROOM_TEMPERATURE.address) is block
    else:
        assert data.block_for(ble_bindings.ROOM_TEMPERATURE.address) is None


async def test_mocked_lifecycle_never_claims_hardware_connection(
    mocked_payload, mocked_identity
):
    """Starting and restarting an offline controller unlocks saved words without making them fresh."""
    # 1. An inactive mocked controller cannot answer register requests.
    recording = parse_mocked_diagnostics(mocked_payload, identity=mocked_identity)
    controller: MaestroBleControllerInterface = MockedBleController(recording)
    with pytest.raises(MockedBleControllerInactiveError):
        await controller.read_registers(0x1000, 4)

    # 2. Read, stop, and restart the exact same recording.
    await controller.async_start()
    first = await controller.read_registers(0x1000, 4)
    await controller.async_stop()
    with pytest.raises(MockedBleControllerInactiveError):
        await controller.read_registers(0x1000, 4)
    await controller.async_start()
    second = await controller.read_registers(0x1000, 4)
    await controller.async_stop()

    # 3. Words, physical identity and capture time survive without a hardware claim.
    assert second == first
    assert second.address == 0x1000
    assert second.values == (0, 0x1234, 0xFFFF, 0xABCD)
    assert second.captured_at == datetime.fromisoformat(mocked_payload["captured_at"])
    assert second.origin == "mocked_diagnostics"
    assert controller.identity == mocked_identity
    assert not controller.is_connected


@pytest.mark.parametrize("cleanup_fails", [False, True])
async def test_real_controller_rejects_disconnect_during_identification(
    mocked_identity, cleanup_fails
):
    """A serial reply cannot validate a session that already disconnected, even when cleanup also fails."""
    # 1. A client starts connected but loses its physical link while identification completes.
    client = Mock(spec=MczBleClient)
    client.is_connected = True
    client.connect = AsyncMock()
    client.disconnect = AsyncMock(
        side_effect=BleakError("Cleanup failed") if cleanup_fails else None
    )

    async def identify(active_client):
        active_client.is_connected = False
        return mocked_identity.unique_code

    with (
        patch(
            "custom_components.maestro_mcz.maestro.ble.controller.controller.MczBleClient",
            return_value=client,
        ) as factory,
        patch(
            "custom_components.maestro_mcz.maestro.ble.controller.controller.async_read_serial_number",
            side_effect=identify,
        ),
    ):
        controller = MaestroBleController(
            mocked_identity, lambda: BLEDevice("AA:BB:CC:DD:EE:FF", "Example", {})
        )
        # 2. Startup reports the lost link and attempts explicit cleanup.
        with pytest.raises(
            MczBleConnectionError, match="disconnected during identification"
        ):
            await controller.async_start()
        # 3. No reading or replacement client can masquerade as a verified live session.
        assert not controller.is_connected
        with pytest.raises(
            MczBleConnectionError, match="identity has not been verified"
        ):
            await controller.read_registers(806, 1)
        client.disconnect.assert_awaited_once()
        factory.assert_called_once()


@pytest.mark.parametrize("registers", [[], [{"address": 0x1000, "values": [0]}]])
async def test_missing_registers_never_turn_into_zeroes(
    mocked_payload, mocked_identity, registers
):
    """Missing words must fail explicitly, even when a neighboring register really contains zero."""
    # 1. Required words and optional identity/evidence fields are absent.
    mocked_payload["registers"] = registers
    mocked_payload.pop("raw_evidence")
    mocked_payload["identity"].pop("serial_number")
    recording = parse_mocked_diagnostics(mocked_payload, identity=mocked_identity)
    controller = MockedBleController(recording)
    await controller.async_start()

    # 2. The recording cannot answer the complete requested block.
    with pytest.raises(MockedBleRegistersMissingError, match="absent"):
        await controller.read_registers(0x1000, 2)

    # 3. No substitute words, hardware connection or serial are invented.
    assert controller.serial is None
    assert not controller.is_connected
    assert recording.raw_evidence == ()
    await controller.async_stop()


@pytest.mark.parametrize("multiple", [False, True])
async def test_mocked_explicitly_rejects_writes(
    mocked_payload, mocked_identity, multiple
):
    """A register recording cannot quietly accept a command or mutate saved data."""
    # 1. Saved words are accessible, but there is no hardware or write simulation.
    recording = parse_mocked_diagnostics(mocked_payload, identity=mocked_identity)
    controller: MaestroBleControllerInterface = MockedBleController(recording)
    await controller.async_start()
    before = await controller.read_registers(0x1000, 1)

    # 2. Attempting to write through the common transport interface fails visibly.
    with pytest.raises(NotImplementedError, match="do not implement register writes"):
        if multiple:
            await controller.write_registers(900, (0x0101, 2028, 0, 0x0500, 0x0101))
        else:
            await controller.write_register(0x1000, 1)

    # 3. The captured word and provenance are untouched.
    after = await controller.read_registers(0x1000, 1)
    assert after == before
    assert after.values == (0,)
    assert not controller.is_connected
    await controller.async_stop()


@pytest.mark.parametrize(
    ("field", "expected_error"),
    [
        ("format", ValueError),
        ("version", ValueError),
        ("identity", ValueError),
        ("captured_at", ValueError),
        ("registers", TypeError),
    ],
)
def test_mocked_rejects_missing_required_diagnostics_fields(
    mocked_payload, mocked_identity, field, expected_error
):
    """Reject incomplete diagnostics before creating a usable mocked controller."""
    # 1. A required field was lost from the recording.
    mocked_payload.pop(field)
    # 2. Parsing must fail against the known physical stove.
    with pytest.raises(expected_error):
        parse_mocked_diagnostics(mocked_payload, identity=mocked_identity)
    # 3. Rejection, rather than fabricated words, is the expected result.


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("format", "cloud"),
        ("version", 0),
        ("version", 2),
        ("version", True),
        ("version", "1"),
        ("identity", {}),
        ("identity", {"unique_code": None}),
        ("identity", {"unique_code": True}),
        ("identity", {"unique_code": ""}),
        ("identity", {"unique_code": " "}),
        ("identity", {"unique_code": "ANOTHER-STOVE"}),
        ("identity", {"unique_code": "SERIAL-001", "serial_number": False}),
        ("identity", {"unique_code": "SERIAL-001", "serial_number": ""}),
        ("captured_at", None),
        ("captured_at", True),
        ("captured_at", "not-a-timestamp"),
        ("captured_at", "2026-01-02"),
        ("captured_at", "2026-01-02T03:04:05"),
        ("registers", [None]),
        ("registers", [{1: 0}]),
        ("registers", [{}]),
        ("registers", [{"address": True, "values": [0]}]),
        ("registers", [{"address": -1, "values": [0]}]),
        ("registers", [{"address": 0x10000, "values": [0]}]),
        ("registers", [{"address": 0xFFFF, "values": [0, 1]}]),
        ("registers", [{"address": 0, "values": None}]),
        ("registers", [{"address": 0, "values": []}]),
        ("registers", [{"address": 0, "values": [0] * 126}]),
        ("registers", [{"address": 0, "values": [True]}]),
        ("registers", [{"address": 0, "values": [False]}]),
        ("registers", [{"address": 0, "values": [1.0]}]),
        ("registers", [{"address": 0, "values": ["1"]}]),
        ("registers", [{"address": 0, "values": [-1]}]),
        ("registers", [{"address": 0, "values": [0x10000]}]),
        ("raw_evidence", "ffff"),
        ("raw_evidence", [False]),
        ("raw_evidence", [""]),
        ("raw_evidence", ["f"]),
        ("raw_evidence", ["not-hex"]),
    ],
)
def test_mocked_rejects_invalid_diagnostics_values(
    mocked_payload, mocked_identity, field, value
):
    """Malformed identity, provenance or register words must fail before exposing any saved data."""
    # 1. One field is corrupt even though the rest looks valid.
    mocked_payload[field] = value
    # 2. Load it for the known physical stove without coercing invalid values.
    with pytest.raises(ValueError):
        parse_mocked_diagnostics(mocked_payload, identity=mocked_identity)
    # 3. No controller is created from the invalid recording.


@pytest.mark.parametrize("registers", [None, {}])
def test_mocked_requires_a_register_block_list(
    mocked_payload, mocked_identity, registers
):
    """A missing or wrongly shaped register collection must not silently become an empty recording."""
    # 1. The register collection has the wrong type.
    mocked_payload["registers"] = registers
    # 2. Require an explicit list, including when there are no captured register blocks.
    with pytest.raises(TypeError, match="list of register blocks"):
        parse_mocked_diagnostics(mocked_payload, identity=mocked_identity)
    # 3. No successful controller was created from an invalid collection.


@pytest.mark.parametrize("payload", [None, [], "diagnostics", {1: "not-diagnostics"}])
def test_mocked_requires_a_diagnostics_object(mocked_identity, payload):
    """Unrelated file shapes are rejected rather than guessed or coerced."""
    # 1. The supplied content is not a BLE diagnostics object.
    # 2. Loading it must fail explicitly.
    with pytest.raises(ValueError):
        parse_mocked_diagnostics(payload, identity=mocked_identity)
    # 3. Neither live nor saved data has been invented.


def test_mocked_rejects_conflicting_known_serial(mocked_payload):
    """A matching stove code must not hide a conflicting recorded hardware serial."""
    # 1. The caller knows the hardware serial independently of the recording.
    identity = StoveIdentity(
        "SERIAL-001", "Sample stove", "Synthetic stove", serial_number="DIFFERENT"
    )
    # 2. The recording claims the same stove code but a different serial.
    with pytest.raises(ValueError, match="serial_number does not match"):
        parse_mocked_diagnostics(mocked_payload, identity=identity)
    # 3. The conflicting recording is not accepted.


@pytest.mark.parametrize("address", [0x1000, 0x1001, 0x1002])
def test_mocked_rejects_overlapping_register_blocks(
    mocked_payload, mocked_identity, address
):
    """Conflicting saved ranges must not make a register's answer depend on file order."""
    # 1. A second block overlaps the first, even if its value might match.
    mocked_payload["registers"][1] = {"address": address, "values": [0]}
    # 2. Reject ambiguous recordings instead of choosing one block silently.
    with pytest.raises(ValueError, match="must not overlap"):
        parse_mocked_diagnostics(mocked_payload, identity=mocked_identity)
    # 3. No uncertain source has been selected.


async def test_mocked_preserves_words_without_packet_or_feature_interpretation(
    mocked_payload, mocked_identity
):
    """Unsigned words and subranges stay exact; raw evidence never supplies missing values."""
    # 1. Arbitrary unsigned words have no assigned feature, scaling or sentinel convention.
    original = deepcopy(mocked_payload)
    recording = parse_mocked_diagnostics(mocked_payload, identity=mocked_identity)
    controller = MockedBleController(recording)
    await controller.async_start()
    # 2. Read a strict subrange and one crossing two adjacent saved blocks.
    subset = await controller.read_registers(0x1001, 2)
    adjacent = await controller.read_registers(0x1002, 2)
    # 3. Zero/max values are not interpreted and opaque raw evidence remains separate.
    assert subset.address == 0x1001
    assert subset.values == (0x1234, 0xFFFF)
    assert adjacent.values == (0xFFFF, 0xABCD)
    assert recording.raw_evidence == tuple(original["raw_evidence"])
    await controller.async_stop()


@pytest.mark.parametrize(
    ("address", "count"),
    [(True, 1), (-1, 1), (0x10000, 1), (0, True), (0, 0), (0, 126), (0xFFFF, 2)],
)
async def test_mocked_rejects_invalid_register_requests(
    mocked_payload, mocked_identity, address, count
):
    """The mocked boundary accepts the same bounded register ranges as the protocol client."""
    # 1. Valid saved data does not make an invalid Modbus range meaningful.
    controller = MockedBleController(
        parse_mocked_diagnostics(mocked_payload, identity=mocked_identity)
    )
    await controller.async_start()
    # 2. Reject malformed requests before reading the recording.
    with pytest.raises(ValueError, match="holding-register range"):
        await controller.read_registers(address, count)
    # 3. This validation does not start hardware or invent an answer.
    assert not controller.is_connected
    await controller.async_stop()


@pytest.mark.parametrize("use_saved_diagnostics", [False, True])
async def test_register_consumer_accepts_interchangeable_ble_controllers(
    mocked_payload, mocked_identity, use_saved_diagnostics, tmp_path
):
    """Swap controllers through the same register consumer without adding any BLE feature adapter."""
    # 1. Both implementations expose the same synthetic transport-level words.
    recording = parse_mocked_diagnostics(mocked_payload, identity=mocked_identity)
    expected = BleRegisterValues(
        0x1000,
        (0, 0x1234, 0xFFFF, 0xABCD),
        recording.captured_at,
        "mocked_diagnostics",
    )
    controller: MaestroBleControllerInterface
    if use_saved_diagnostics:
        diagnostics_file = tmp_path / "ble-diagnostics.json"
        diagnostics_file.write_text(json.dumps(mocked_payload), encoding="utf-8")
        controller = await MockedBleController.async_from_diagnostics_file(
            diagnostics_file, identity=mocked_identity
        )
    else:
        memory_controller = create_autospec(
            MaestroBleControllerInterface, instance=True, spec_set=True
        )
        memory_controller.identity = mocked_identity
        memory_controller.is_connected = False
        memory_controller.read_registers.return_value = expected
        controller = memory_controller

    async def consume_registers(
        selected: MaestroBleControllerInterface,
    ) -> BleRegisterValues:
        await selected.async_start()
        try:
            return await selected.read_registers(0x1000, 4)
        finally:
            await selected.async_stop()

    # 2. This exact consumer uses only the common interface, not file or feature internals.
    result = await consume_registers(controller)
    # 3. Identity and provenance survive substitution without live-availability claims.
    assert controller.identity == mocked_identity
    assert result == expected
    assert result.origin == "mocked_diagnostics"
    assert not controller.is_connected


@pytest.mark.parametrize("recorded", [False, True])
async def test_scoped_ble_handover_rejects_other_stove_and_stops_reads(
    mocked_payload, mocked_identity, recorded
):
    """Both BLE controllers must reject a foreign release scope and revoke their own read admission."""
    # 1. The controller admits its configured stove, using no real BLE backend.
    client = Mock(spec=MczBleClient)
    client.is_connected = True
    client.owns_connection = True
    client.connect = AsyncMock()

    async def disconnect():
        client.is_connected = False
        client.owns_connection = False

    client.disconnect = AsyncMock(side_effect=disconnect)
    with patch(
        "custom_components.maestro_mcz.maestro.ble.controller.controller.MczBleClient",
        return_value=client,
    ) as create_client:
        if recorded:
            controller = MockedBleController(
                parse_mocked_diagnostics(mocked_payload, identity=mocked_identity)
            )
        else:
            controller = MaestroBleController(
                mocked_identity, lambda: BLEDevice("AA:BB:CC:DD:EE:FF", "Sample", {})
            )
    with patch(
        "custom_components.maestro_mcz.maestro.ble.controller.controller.async_read_serial_number",
        AsyncMock(return_value=mocked_identity.unique_code),
    ):
        await controller.async_start()
    lifecycle = controller.lifecycle_for(mocked_identity)
    # 2. A wrong device cannot stop this source; the common release then drains its actual owner.
    with pytest.raises(ValueError, match="different stove"):
        controller.lifecycle_for(StoveIdentity("OTHER-STOVE", "Other", None))
    assert not lifecycle.release_complete
    await async_release_transport(lifecycle)
    # 3. No recording or physical register read can bypass stopped admission.
    assert lifecycle.release_complete
    with pytest.raises((MockedBleControllerInactiveError, MczBleConnectionError)):
        await controller.read_registers(0x1000, 4)
    client.read_registers.assert_not_called()
    assert create_client.call_count == (0 if recorded else 1)
    assert client.disconnect.await_count == (0 if recorded else 1)


@pytest.mark.parametrize(
    ("field", "value"),
    [("captured_at", datetime(2026, 1, 2)), ("origin", "unknown")],
)
def test_register_results_require_honest_provenance(
    mocked_payload, mocked_identity, field, value
):
    """A controller cannot label words with an ambiguous timestamp or unrecognized source."""
    # 1. A valid register result came from a saved recording.
    recording = parse_mocked_diagnostics(mocked_payload, identity=mocked_identity)
    # 2. Direct controller results must validate provenance too, not just JSON files.
    with pytest.raises(ValueError):
        replace(recording.registers[0], **{field: value})
    # 3. No misleading result was constructed.


@pytest.mark.parametrize(
    ("contents", "expected_error"),
    [(None, FileNotFoundError), ("{", json.JSONDecodeError), ("{}", ValueError)],
)
async def test_mocked_controller_reports_unusable_diagnostics_files(
    mocked_identity, tmp_path, contents, expected_error
):
    """Missing or broken files must fail before a mocked controller can expose data."""
    # 1. The file is missing, invalid JSON or not the supported BLE format.
    diagnostics_file = tmp_path / "ble-diagnostics.json"
    if contents is not None:
        diagnostics_file.write_text(contents, encoding="utf-8")
    # 2. Load using the same controller factory as a valid recording.
    with pytest.raises(expected_error):
        await MockedBleController.async_from_diagnostics_file(
            diagnostics_file, identity=mocked_identity
        )
    # 3. No successful controller or invented words are returned.


@pytest.mark.parametrize("multiple", [False, True])
async def test_real_ble_writes_require_verified_identity(mocked_identity, multiple):
    """A controller must not submit a command until this physical stove has been identified."""
    # 1. Construction alone does not identify the physical stove.
    controller = MaestroBleController(mocked_identity, lambda: None)
    # 2. A command is rejected before reaching the underlying register client.
    method = "write_registers" if multiple else "write_register"
    with patch.object(controller._lifecycle.client, method) as write:
        with pytest.raises(MczBleConnectionError, match="identity"):
            if multiple:
                await controller.write_registers(900, (0x0101, 2028, 0, 0x0500, 0x0101))
            else:
                await controller.write_register(1022, 1)
        write.assert_not_called()
    # 3. Supplied metadata is unchanged and no connection has been claimed.
    assert controller.identity == mocked_identity
    assert controller.serial == mocked_identity.serial_number
    assert not controller.is_connected
