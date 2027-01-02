"""Explicit BLE sessions, bounded exchanges and cleanup without real hardware."""

import asyncio
import errno
import logging
import os
from unittest.mock import AsyncMock, Mock, PropertyMock, patch

import pytest
from bleak import BleakError
from bleak.backends import BleakBackend
from bleak.backends.bluezdbus.client import BleakClientBlueZDBus
from bleak.backends.client import BaseBleakClient
from bleak.backends.device import BLEDevice
from bleak.exc import BleakDBusError
from dbus_fast import Message, MessageType
from habluetooth import (
    BaseHaRemoteScanner,
    BluetoothScannerDevice,
    HaBluetoothConnector,
    wrappers,
)

from custom_components.maestro_mcz.maestro.ble import ble_client as client_module
from custom_components.maestro_mcz.maestro.ble import feature_bindings as ble_bindings
from custom_components.maestro_mcz.maestro.ble.ble_client import (
    MczBleClient,
    MczBleConfigurationError,
    MczBleConnectionError,
    MczBleProtocolError,
)
from custom_components.maestro_mcz.maestro.ble.controller import (
    controller as identity_controller,
)
from custom_components.maestro_mcz.maestro.features.identity import StoveIdentity

READ_REQUEST = bytes.fromhex("010300000001")
READ_REPLY = bytes.fromhex("010302abcd")
WRITE_REQUEST = bytes.fromhex("010600001234")


async def test_native_ha_wrapper_routes_and_tracks_proxy_connection(
    ble_device, ble_gatt
):
    """The real HA wrapper must select a proxy backend and track its owned link through release."""
    # 1. HA knows a proxy path, although the caller's initial device has no proxy details.
    proxy_device = BLEDevice(
        ble_device.address, "Sample stove", {"source": "sample-proxy"}
    )
    backend = Mock(spec=BaseBleakClient)
    backend.services = ble_gatt.services
    backend.is_connected = False
    selected_devices = []

    class ProxyBackend:
        """Replace only physical GATT construction, leaving HA route selection real."""

        def __new__(cls, device, **kwargs):
            selected_devices.append(device)
            return backend

    async def connected(*args, **kwargs):
        backend.is_connected = True

    async def disconnected():
        backend.is_connected = False

    backend.connect.side_effect = connected
    backend.disconnect.side_effect = disconnected
    scanner = Mock(spec=BaseHaRemoteScanner)
    scanner.name = "Sample proxy"
    scanner.source = "sample-proxy"
    scanner.adapter_idx = None
    scanner._clients = set()
    scanner.connector = HaBluetoothConnector(
        client=ProxyBackend, source=scanner.source, can_connect=lambda: True
    )
    scanner.get_allocations.return_value = None
    advertisement = Mock(rssi=-50)
    scanner.get_discovered_device_advertisement_data.return_value = (
        proxy_device,
        advertisement,
    )
    path = Mock(
        spec=BluetoothScannerDevice,
        ble_device=proxy_device,
        advertisement=advertisement,
        scanner=scanner,
    )
    path.score_connection_path.return_value = 50
    busy_scanner = Mock(spec=BaseHaRemoteScanner)
    busy_scanner.name = "Sample busy proxy"
    busy_scanner.connector = HaBluetoothConnector(
        client=ProxyBackend, source="sample-busy-proxy", can_connect=lambda: False
    )
    busy_scanner.get_allocations.return_value = None
    busy_path = Mock(
        spec=BluetoothScannerDevice,
        ble_device=BLEDevice(
            ble_device.address, "Sample stove", {"source": "sample-busy-proxy"}
        ),
        advertisement=Mock(rssi=-30),
        scanner=busy_scanner,
    )
    busy_path.score_connection_path.return_value = 100
    manager = Mock()
    manager.shutdown = False
    manager.async_scanner_devices_by_address.return_value = [busy_path, path]
    manager.async_scanner_by_source.return_value = scanner
    client = MczBleClient()
    with (
        patch.object(wrappers, "get_manager", return_value=manager),
        patch(
            "bleak.get_platform_client_backend_type",
            side_effect=AssertionError(
                "Proxy route bypassed by local client construction"
            ),
        ),
        patch(
            "bleak_retry_connector.get_connected_devices",
            new=AsyncMock(return_value=[]),
        ),
    ):
        try:
            # 2. Use the real connector, wrapper, subscription and encrypted request path.
            await client.connect(ble_device)
            assert selected_devices == [proxy_device]
            assert client._client in scanner._clients
            assert client.is_connected
            assert client._client._backend is backend
            manager.async_allocate_connection_slot.assert_not_called()
            scanner._add_connecting.assert_called_once_with(ble_device.address)
            scanner._finished_connecting.assert_called_once_with(
                ble_device.address, True
            )
            busy_scanner._add_connecting.assert_not_called()

            async def reply(characteristic, frame, response):
                assert response is False
                callback = backend.start_notify.await_args.args[1]
                callback(bytearray(client._build_frame(READ_REPLY)))

            backend.write_gatt_char.side_effect = reply
            result = await client.read_registers(0, 1)
            assert result == [0xABCD]
            backend.write_gatt_char.assert_awaited_once()
        finally:
            await client.disconnect()
    # 3. HA no longer tracks a released link and no parallel local client was constructed.
    assert not scanner._clients
    assert not client.owns_connection
    backend.stop_notify.assert_awaited_once()
    backend.disconnect.assert_awaited_once()


async def test_connection_settles_for_two_seconds_before_notifications_and_identity(
    ble_device, ble_connector, ble_gatt, ble_reply, ble_setup_settle_delay, monkeypatch
):
    """Allow the link to settle before subscription and confirm capacity before any exchange."""
    # 1. Restore the real delay and observe connection establishment.
    monkeypatch.setattr(client_module, "_SETUP_SETTLE_DELAY", ble_setup_settle_delay)
    client = MczBleClient()
    link_ready = asyncio.Event()
    loop = asyncio.get_running_loop()
    established_at = 0.0

    async def establish(*args, **kwargs):
        nonlocal established_at
        established_at = loop.time()
        link_ready.set()
        return ble_gatt

    async def subscribe(*args, **kwargs):
        assert loop.time() - established_at >= 2.0

    ble_connector.side_effect = establish
    ble_gatt.start_notify.side_effect = subscribe
    # 2. The owned link remains unavailable and sends nothing during settling.
    opening = asyncio.create_task(client.connect(ble_device))
    try:
        await link_ready.wait()
        assert client.owns_connection
        assert not client.is_connected
        ble_gatt.start_notify.assert_not_awaited()
        ble_gatt.write_gatt_char.assert_not_awaited()
        await opening
        # 3. Only the settled, subscribed connection can send an identity read.
        ble_reply(client, READ_REPLY)
        result = await client.read_registers(0, 1)
        assert result == [0xABCD]
        assert client.is_connected
        ble_gatt.start_notify.assert_awaited_once()
        ble_gatt.write_gatt_char.assert_awaited_once()
    finally:
        await client.disconnect()


@pytest.mark.parametrize("failure", ["cancel", "disconnect", "timeout"])
async def test_interrupted_connection_settling_releases_without_subscribing(
    ble_device, ble_connector, ble_gatt, ble_setup_settle_delay, monkeypatch, failure
):
    """Stopping or losing the link during settling must not subscribe or leave physical ownership."""
    # 1. GATT is established, but the actual two-second settling interval is still pending.
    monkeypatch.setattr(client_module, "_SETUP_SETTLE_DELAY", ble_setup_settle_delay)
    if failure == "timeout":
        monkeypatch.setattr(client_module, "_CONNECT_TIMEOUT", 0.02)
    client = MczBleClient()
    link_ready = asyncio.Event()

    async def establish(*args, **kwargs):
        link_ready.set()
        return ble_gatt

    ble_connector.side_effect = establish
    opening = asyncio.create_task(client.connect(ble_device))
    await link_ready.wait()
    # 2. Explicit stop, backend loss or the setup deadline interrupts settling.
    if failure == "cancel":
        await client.disconnect()
        expected = asyncio.CancelledError
    elif failure == "disconnect":
        ble_gatt.is_connected = False
        ble_connector.await_args.kwargs["disconnected_callback"](ble_gatt)
        expected = MczBleConnectionError
    else:
        expected = TimeoutError
    with pytest.raises(expected):
        await opening
    # 3. No notification subscription or frame escaped the failed opening.
    ble_gatt.start_notify.assert_not_awaited()
    ble_gatt.write_gatt_char.assert_not_awaited()
    ble_gatt.disconnect.assert_awaited_once()
    assert not client.is_connected
    assert not client.owns_connection
    assert client._acquired_write_capacity is None


@pytest.mark.parametrize(
    ("mtu", "calendar"),
    [
        (23, False),
        (34, False),
        (35, False),
        (35, True),
        (50, True),
        (51, True),
        (517, True),
    ],
)
async def test_bluez_acquires_real_capacity_before_identity_requests(
    ble_device, ble_connector, ble_gatt, ble_reply, mtu, calendar
):
    """Subscribe before probing BlueZ MTU, keeping the session unready until capacity is confirmed."""
    # 1. BlueZ keeps reporting 20 even when its acquired MTU supports larger frames.
    characteristic = ble_gatt.services.get_characteristic.return_value
    characteristic.max_write_without_response_size = 20
    characteristic.uuid = client_module._CHAR_WRITE
    characteristic.handle = 17
    characteristic.properties = ["write-without-response"]
    backend = Mock(spec=BleakClientBlueZDBus)
    backend.services = ble_gatt.services
    backend.services.characteristics = {17: characteristic}
    backend.mtu_size = mtu
    ble_gatt._backend = backend
    ble_gatt.backend_id = BleakBackend.BLUEZ_DBUS
    client = MczBleClient()

    async def acquire_mtu():
        ble_gatt.start_notify.assert_awaited_once()
        ble_gatt.write_gatt_char.assert_not_awaited()
        assert not client.is_connected

    backend._acquire_mtu.side_effect = acquire_mtu
    # 2. Setup subscribes first and confirms capacity before the first request.
    try:
        if mtu - 3 < 32:
            with pytest.raises(
                MczBleConfigurationError, match="Outbound fragmentation"
            ):
                await client.connect(ble_device)
            assert not client.is_connected
            assert not client.owns_connection
            ble_gatt.start_notify.assert_awaited_once()
            ble_gatt.stop_notify.assert_awaited_once()
            ble_gatt.write_gatt_char.assert_not_awaited()
        else:
            await client.connect(ble_device)
            assert characteristic.max_write_without_response_size == 20
            ble_reply(client, bytes.fromhex("011003840005") if calendar else READ_REPLY)
            request = (
                client.write_registers(900, (0x0101, 2028, 0, 0x0500, 0x0101))
                if calendar
                else client.read_registers(0, 1)
            )
            frame_size = 48 if calendar else 32
            if mtu - 3 < frame_size:
                with pytest.raises(MczBleConfigurationError, match="fragmentation"):
                    await request
                ble_gatt.write_gatt_char.assert_not_awaited()
            else:
                result = await request
                assert result == (None if calendar else [0xABCD])
                ble_gatt.write_gatt_char.assert_awaited_once()
                assert len(ble_gatt.write_gatt_char.await_args.args[1]) == frame_size
                assert client._acquired_write_capacity == min(mtu - 3, 512)
        backend._acquire_mtu.assert_awaited_once()
    finally:
        await client.disconnect()
    # 3. Acquired capacity belongs only to the released session.
    assert client._acquired_write_capacity is None


async def test_bluez_acquired_descriptor_is_closed_after_subscription_before_exchanges(
    ble_device, ble_connector, ble_gatt
):
    """Probe BlueZ only after subscription and release its temporary descriptor before any exchange."""
    # 1. A synthetic BlueZ reply supplies an actual local descriptor, not a device connection.
    characteristic = ble_gatt.services.get_characteristic.return_value
    characteristic.max_write_without_response_size = 20
    characteristic.uuid = client_module._CHAR_WRITE
    characteristic.handle = 17
    characteristic.properties = ["write-without-response"]
    characteristic.obj = ("/org/bluez/hci0/dev_FAKE/service001/char001", {})
    backend = Mock(spec=BleakClientBlueZDBus)
    backend.services = ble_gatt.services
    backend.services.characteristics = {17: characteristic}
    backend.mtu_size = 517
    ble_gatt._backend = backend
    ble_gatt.backend_id = BleakBackend.BLUEZ_DBUS
    read_fd, write_fd = os.pipe()
    descriptor_closed = False
    backend._bus = Mock()
    backend._bus.call = AsyncMock(
        return_value=Message(
            message_type=MessageType.METHOD_RETURN,
            reply_serial=1,
            signature="hq",
            body=[0, 517],
            unix_fds=[read_fd],
        )
    )

    async def acquire_mtu():
        nonlocal descriptor_closed
        ble_gatt.start_notify.assert_awaited_once()
        await BleakClientBlueZDBus._acquire_mtu(backend)
        with pytest.raises(OSError) as closed:
            os.fstat(read_fd)
        assert closed.value.errno == errno.EBADF
        descriptor_closed = True

    backend._acquire_mtu.side_effect = acquire_mtu
    client = MczBleClient()
    try:
        # 2. Subscribe and then run Bleak's actual acquisition.
        await client.connect(ble_device)
        # 3. Only the exact command characteristic was acquired, and its descriptor is closed.
        request = backend._bus.call.await_args.args[0]
        assert request.member == "AcquireWrite"
        assert request.path == characteristic.obj[0]
        assert descriptor_closed
        assert client.is_connected
        ble_gatt.write_gatt_char.assert_not_awaited()
    finally:
        await client.disconnect()
        os.close(write_fd)
        if not descriptor_closed:
            os.close(read_fd)


async def test_bluez_mtu_acquisition_does_not_use_another_characteristic(
    ble_device, ble_connector, ble_gatt
):
    """Bleak's first-characteristic acquisition must not validate a different command path."""
    # 1. Another write characteristic would be chosen by Bleak's acquisition method.
    characteristic = ble_gatt.services.get_characteristic.return_value
    characteristic.max_write_without_response_size = 20
    characteristic.handle = 17
    other = Mock(uuid="0000abf3-0000-1000-8000-00805f9b34fb", handle=18)
    other.properties = ["write-without-response"]
    backend = Mock(spec=BleakClientBlueZDBus)
    backend.services = ble_gatt.services
    backend.services.characteristics = {18: other}
    ble_gatt._backend = backend
    ble_gatt.backend_id = BleakBackend.BLUEZ_DBUS
    client = MczBleClient()
    # 2. Refuse acquisition without sending anything or substituting a characteristic.
    with pytest.raises(MczBleConfigurationError, match="MCZ write characteristic"):
        await client.connect(ble_device)
    # 3. The failed opening has released its physical client.
    backend._acquire_mtu.assert_not_awaited()
    ble_gatt.start_notify.assert_awaited_once()
    ble_gatt.stop_notify.assert_awaited_once()
    ble_gatt.write_gatt_char.assert_not_awaited()
    assert not client.owns_connection


@pytest.mark.parametrize("failure", ["disconnect", "timeout", "cancel"])
async def test_failed_mtu_acquisition_never_starts_an_exchange(
    ble_device, ble_connector, ble_gatt, failure, caplog
):
    """An interrupted MTU setup must release its session before any identity or control exchange."""
    # 1. A local BlueZ connection has not yet established its payload capacity.
    caplog.set_level(logging.DEBUG, logger=client_module.__name__)
    characteristic = ble_gatt.services.get_characteristic.return_value
    characteristic.max_write_without_response_size = 20
    characteristic.uuid = client_module._CHAR_WRITE
    characteristic.handle = 17
    characteristic.properties = ["write-without-response"]
    backend = Mock(spec=BleakClientBlueZDBus)
    backend.services = ble_gatt.services
    backend.services.characteristics = {17: characteristic}
    backend.mtu_size = 517
    ble_gatt._backend = backend
    ble_gatt.backend_id = BleakBackend.BLUEZ_DBUS
    client = MczBleClient()
    started = asyncio.Event()

    async def acquire_mtu():
        started.set()
        if failure == "disconnect":
            ble_gatt.is_connected = False
            return
        await asyncio.Event().wait()

    backend._acquire_mtu.side_effect = acquire_mtu
    # 2. Disconnect, timeout or cancel after subscription while capacity is still pending.
    with patch.object(client_module, "_CAPACITY_TIMEOUT", 0.02):
        opening = asyncio.create_task(client.connect(ble_device))
        await started.wait()
        assert not client.is_connected
        if failure == "cancel":
            opening.cancel()
        expected = {
            "disconnect": MczBleConnectionError,
            "timeout": TimeoutError,
            "cancel": asyncio.CancelledError,
        }[failure]
        with pytest.raises(expected):
            await opening
    # 3. No frame was sent and no capacity survives failed setup.
    ble_gatt.start_notify.assert_awaited_once()
    if failure == "disconnect":
        ble_gatt.stop_notify.assert_not_awaited()
    else:
        ble_gatt.stop_notify.assert_awaited_once()
    ble_gatt.write_gatt_char.assert_not_awaited()
    ble_gatt.disconnect.assert_awaited_once()
    assert not client.owns_connection
    assert client._acquired_write_capacity is None
    assert "phase=write_capacity" in caplog.text
    assert "subscribed=True" in caplog.text
    assert ble_device.address not in caplog.text


async def test_non_bluez_connection_waits_for_public_write_capacity(
    ble_device, ble_connector, ble_gatt
):
    """A proxy or another platform may publish its real capacity after initial connection."""
    # 1. No BlueZ-specific operation is available on this connection.
    characteristic = ble_gatt.services.get_characteristic.return_value
    characteristic.max_write_without_response_size = 20
    backend = Mock(spec=BleakClientBlueZDBus)
    ble_gatt._backend = backend
    ble_gatt.backend_id = "esphome"
    client = MczBleClient()
    # 2. Connection setup waits while the public characteristic capacity updates.
    opening = asyncio.create_task(client.connect(ble_device))
    await asyncio.sleep(0.01)
    ble_gatt.start_notify.assert_awaited_once()
    assert not client.is_connected
    characteristic.max_write_without_response_size = 32
    try:
        await opening
        assert client.is_connected
        assert client._acquired_write_capacity is None
        backend._acquire_mtu.assert_not_awaited()
        ble_gatt.start_notify.assert_awaited_once()
        ble_gatt.write_gatt_char.assert_not_awaited()
    finally:
        await client.disconnect()


@pytest.fixture
async def history_controller(ble_device):
    """Keep verified controller ownership real while supplying synthetic register replies."""
    client = Mock(spec=MczBleClient)
    client.is_connected = True
    client.connect = AsyncMock()
    client.disconnect = AsyncMock()

    async def read(address, count):
        if address == 2780:
            raw = b"SERIAL-001".ljust(16, b"\0")
            return [int.from_bytes(raw[i : i + 2], "little") for i in range(0, 16, 2)]
        return [0] * count

    client.read_registers = AsyncMock(side_effect=read)
    with patch.object(identity_controller, "MczBleClient", return_value=client):
        controller = identity_controller.MaestroBleController(
            StoveIdentity("SERIAL-001", "Sample stove", "Sample M2"), lambda: ble_device
        )
    await controller.async_start()
    client.read_registers.reset_mock()
    yield controller, client
    await controller.async_stop()


@pytest.mark.parametrize(
    "header,address",
    [(0, None), (0x0101, 2028), (0x6363, 2420), (100, 2424), (0x0164, 2028)],
)
async def test_alarm_history_reads_only_newest_insertion_with_header_confirmation(
    history_controller, header, address
):
    """Newest means ring insertion order, even when its timestamp is older than another slot."""
    # 1. Other entries would have newer timestamps, but only the selected entry is requested.
    controller, client = history_controller

    async def read(start, count):
        if start == 2026:
            return [header]
        if start == address:
            return [10, 0, 2, 0]
        assert start in (108, 1991)
        return [0] * count

    client.read_registers.side_effect = read
    # 2. Acquire through the existing information path, not through feature enumeration.
    await controller.async_refresh_information()
    # 3. Empty history is unknown; full/wrapped rings use the preceding slot without a dump.
    requests = [(108, 92), (1991, 8), (2026, 1)]
    if address is not None:
        requests.extend(((address, 4), (2026, 1)))
    assert [item.args for item in client.read_registers.await_args_list] == requests
    assert controller.information.read(ble_bindings.LAST_ALARM) == (
        "A02" if address is not None else None
    )
    assert controller.data.registers == ()


@pytest.mark.parametrize("header", [0x0100, 0x0201, 101, 0x6464, 0xFFFF])
async def test_invalid_alarm_history_header_never_requests_a_guessed_record(
    history_controller, header, caplog
):
    """Malformed or unsupported ring metadata must not become an address or fabricated empty alarm."""
    # 1. Information remains readable while the optional ring header is unusable.
    controller, client = history_controller

    async def read(address, count):
        return [header] if address == 2026 else [0] * count

    client.read_registers.side_effect = read
    # 2. Acquire once, retaining the actual header for diagnostics.
    await controller.async_refresh_information()
    # 3. Only this reading is unknown; no extra ring read or physical reconnect is attempted.
    assert controller.information.read(ble_bindings.LAST_ALARM) is None
    assert client.read_registers.await_count == 3
    assert controller.is_connected


async def test_advancing_alarm_header_drops_record_without_retrying_or_reconnecting(
    history_controller, caplog
):
    """A concurrent insertion must not publish a torn latest event or destabilize healthy live controls."""
    # 1. A record is followed by a different, otherwise valid insertion header.
    controller, client = history_controller
    headers = iter((0x0101, 0x0202))

    async def read(address, count):
        if address == 2026:
            return [next(headers)]
        return [10, 0, 1, 0] if address == 2028 else [0] * count

    client.read_registers.side_effect = read
    # 2. The bounded acquisition checks consistency exactly once.
    await controller.async_refresh_information()
    # 3. Preserve actual header evidence, but do not replay reads or expose the mismatched record.
    assert controller.information.read(ble_bindings.LAST_ALARM) is None
    assert controller.information.block_for(2028, 4) is None
    assert client.read_registers.await_count == 5
    assert controller.is_connected
    assert "changed during acquisition" in caplog.text


@pytest.mark.parametrize(
    ("raw", "serial"),
    [(b"SERIAL-001\x00tailxx", "SERIAL-001"), (b" ABC-123        ", "ABC-123")],
)
async def test_identity_read_uses_verified_low_byte_first_serial_words(
    ble_device, raw, serial
):
    """Identify a stove without interpreting features, preserving the serial's verified word order."""
    # 1. Numeric register words encode the first character in their low byte.
    raw = raw.ljust(16, b"\x00")
    words = [
        int.from_bytes(raw[index : index + 2], "little") for index in range(0, 16, 2)
    ]
    client = Mock(spec=MczBleClient)
    client.connect = AsyncMock()
    client.read_registers = AsyncMock(return_value=words)
    client.disconnect = AsyncMock()
    # 2. Run the normal temporary connection owner, including its dedicated serial reader.
    result = await identity_controller.async_identify_stove(ble_device, client=client)
    # 3. Only the identity register block was read and the physical connection was released.
    assert result == serial
    client.connect.assert_awaited_once_with(ble_device)
    client.read_registers.assert_awaited_once_with(0x0ADC, 8)
    client.disconnect.assert_awaited_once()


@pytest.mark.parametrize(
    "words",
    [[], [0] * 8, [0xFFFF] * 8, [0x0102] * 8, [True] * 8, [-1] * 8, [0x10000] * 8],
)
async def test_invalid_identity_never_survives_as_a_successful_connection(
    ble_device, words
):
    """Missing, malformed, empty or non-ASCII serials must fail visibly and still disconnect."""
    # 1. The backend supplied unusable identity words.
    client = Mock(spec=MczBleClient)
    client.connect = AsyncMock()
    client.read_registers = AsyncMock(return_value=words)
    client.disconnect = AsyncMock()
    # 2. No malformed result can become a plausible physical identity.
    with pytest.raises(MczBleProtocolError, match="serial"):
        await identity_controller.async_identify_stove(ble_device, client=client)
    # 3. Identity failure never leaves a BLE connection suppressing Cloud updates.
    client.disconnect.assert_awaited_once()


@pytest.mark.parametrize("stage", ["connect", "read_registers"])
async def test_cancelled_identity_check_releases_temporary_client(ble_device, stage):
    """Cancellation during either connection or serial reading must reach the same cleanup owner."""
    # 1. Hardware is blocked at one stage of the temporary check.
    started = asyncio.Event()
    client = Mock(spec=MczBleClient)
    client.connect = AsyncMock()
    client.read_registers = AsyncMock()
    client.disconnect = AsyncMock()

    async def hang(*args):
        started.set()
        await asyncio.Event().wait()

    getattr(client, stage).side_effect = hang
    # 2. Cancel the actual identity owner, not a flow-level replacement.
    identifying = asyncio.create_task(
        identity_controller.async_identify_stove(ble_device, client=client)
    )
    await started.wait()
    identifying.cancel()
    with pytest.raises(asyncio.CancelledError):
        await identifying
    # 3. Cleanup ran even if connect never returned a ready session.
    client.disconnect.assert_awaited_once()


async def test_explicit_connection_uses_retry_connector_and_subscription(
    ble_device, ble_gatt, ble_connector
):
    """Delegate connection recovery to the supported connector without scanning or automatic reconnects."""
    # 1. The owner has already resolved a connectable device.
    client = MczBleClient()
    assert not client.is_connected
    # 2. Open one explicitly requested session.
    await client.connect(ble_device)
    args = ble_connector.await_args
    # 3. Bound connection attempts, use adequate timeouts and register session-scoped callbacks.
    assert args.args == (client_module._OwnedBleakClient, ble_device, "MCZ")
    assert args.kwargs["max_attempts"] == 3
    assert args.kwargs["timeout"] >= 10
    assert "ble_device_callback" not in args.kwargs
    assert callable(args.kwargs["disconnected_callback"])
    assert ble_gatt.start_notify.await_args.args[0] == client_module._CHAR_NOTIFY
    assert client.is_connected
    await client.disconnect()
    assert not client.is_connected
    ble_gatt.stop_notify.assert_awaited_once()
    ble_gatt.disconnect.assert_awaited_once()


@pytest.mark.parametrize("device", ["AA:BB:CC:DD:EE:FF", None])
async def test_raw_address_cannot_trigger_implicit_discovery(ble_connector, device):
    """Only HA-resolved devices are accepted; a raw address must never start a private scan."""
    # 1. No discovery/adapters are owned by this protocol client.
    client = MczBleClient()
    # 2. Reject a raw address or absent device before calling the connector.
    with pytest.raises(TypeError, match="resolved BLEDevice"):
        await client.connect(device)
    # 3. No connection or implicit scanning was attempted.
    ble_connector.assert_not_awaited()


@pytest.mark.parametrize(
    "error",
    [BleakError("failed"), RuntimeError("unexpected"), asyncio.CancelledError()],
)
async def test_partial_subscription_failure_releases_client(
    ble_device, ble_gatt, ble_connector, error
):
    """Any incomplete subscription, including cancellation, must release its connection."""
    # 1. Establishing GATT works, but notification setup cannot finish.
    ble_gatt.start_notify.side_effect = error
    client = MczBleClient()
    # 2. The original failure is preserved for the caller.
    with pytest.raises(type(error)):
        await client.connect(ble_device)
    # 3. Explicit cleanup ran and nothing claims a live exchange-ready session.
    assert not client.is_connected
    ble_gatt.disconnect.assert_awaited_once()
    ble_gatt.stop_notify.assert_not_awaited()


@pytest.mark.parametrize(
    "original",
    [
        BleakError("[org.bluez.Error.Failed] Subscription rejected"),
        BleakDBusError(
            "org.bluez.Error.NotConnected",
            ["Not Connected: private device identifier"],
        ),
        BleakDBusError("org.example.private_identifier", ["private device identifier"]),
    ],
)
async def test_notification_failure_logs_original_backend_exception_before_cleanup(
    ble_device, ble_gatt, ble_connector, caplog, original
):
    """Preserve subscription errors and safe D-Bus names without logging private backend bodies."""
    # 1. BlueZ rejects subscription; stopping a nonexistent session would add a misleading error.
    ble_gatt.backend_id = BleakBackend.BLUEZ_DBUS
    ble_gatt.start_notify.side_effect = original
    ble_gatt.stop_notify.side_effect = BleakError("No notify session started")
    client = MczBleClient()
    # 2. Normal logging captures the originating exception without changing its type or identity.
    with (
        caplog.at_level(logging.WARNING, logger=client_module.__name__),
        pytest.raises(BleakError) as raised,
        patch.object(client, "_prepare_write_capacity", AsyncMock()) as prepare,
    ):
        await client.connect(ble_device)
    # 3. Cleanup disconnects exactly once without an invalid StopNotify or any exchange.
    assert raised.value is original
    record = next(
        record
        for record in caplog.records
        if "BLE notification setup failed" in record.getMessage()
    )
    assert record.exc_info is None
    assert record.levelno == logging.WARNING
    if (
        isinstance(original, BleakDBusError)
        and original.dbus_error == "org.bluez.Error.NotConnected"
    ):
        assert "org.bluez.Error.NotConnected" in record.getMessage()
    assert "private_identifier" not in caplog.text
    assert "private device identifier" not in caplog.text
    prepare.assert_not_awaited()
    assert "No notify session started" not in caplog.text
    ble_gatt.stop_notify.assert_not_awaited()
    ble_gatt.disconnect.assert_awaited_once()
    ble_gatt.write_gatt_char.assert_not_awaited()
    assert not client.owns_connection


@pytest.mark.parametrize("phase", ["submitting", "waiting_for_reply", "partial_reply"])
async def test_request_failure_logs_safe_operation_and_exchange_context(
    connected_ble_client, ble_gatt, ble_connector, caplog, phase
):
    """A timeout must identify stalled submission or incomplete replies without revealing data."""
    # 1. One owned read either stalls during submission or never receives a complete reply.
    caplog.set_level(logging.DEBUG, logger=client_module.__name__)
    ble_gatt.backend_id = BleakBackend.BLUEZ_DBUS

    async def exchange(*args, **kwargs):
        if phase == "submitting":
            await asyncio.Event().wait()
        elif phase == "partial_reply":
            callback = ble_gatt.start_notify.await_args.args[1]
            callback(None, bytearray(b"##\x02\x01" + b"private-payload!"))

    ble_gatt.write_gatt_char.side_effect = exchange
    # 2. The bounded read fails once and closes its session.
    with pytest.raises(TimeoutError):
        await connected_ble_client._request(READ_REQUEST, timeout=0.01)
    # 3. Failure context retains useful state but no identity, frame or fragment contents.
    request_record = next(
        record.getMessage()
        for record in caplog.records
        if record.getMessage().startswith("BLE request failed:")
    )
    exchange_record = next(
        record.getMessage()
        for record in caplog.records
        if record.getMessage().startswith("BLE exchange failed:")
    )
    assert "backend=BLUEZ_DBUS" in request_record
    assert "function=3; register=0; word_count=1" in request_record
    assert "write_capacity=244" in request_record
    assert "elapsed=" in request_record
    expected_phase = "submitting" if phase == "submitting" else "waiting_for_reply"
    assert f"phase={expected_phase}" in exchange_record
    assert f"submission_completed={phase != 'submitting'}" in exchange_record
    if phase == "partial_reply":
        assert "fragments=1/2" in exchange_record
        assert "fragment_bytes=16" in exchange_record
    assert ble_connector.await_args.args[1].address not in caplog.text
    assert "private-payload" not in caplog.text
    assert b"private-payload!".hex() not in caplog.text
    ble_gatt.write_gatt_char.assert_awaited_once()
    ble_gatt.disconnect.assert_awaited_once()
    assert not connected_ble_client.owns_connection


async def test_successful_request_has_no_failure_context(
    connected_ble_client, ble_reply, caplog
):
    """Successful polling must not produce failure-only debug noise."""
    # 1. Normal debug logging is enabled for a valid cached session.
    caplog.set_level(logging.DEBUG, logger=client_module.__name__)
    ble_reply(connected_ble_client, READ_REPLY)
    # 2. Complete one acknowledged read.
    result = await connected_ble_client.read_registers(0, 1)
    # 3. Ordinary success emits none of the added failure diagnostics.
    assert result == [0xABCD]
    assert "BLE request failed:" not in caplog.text
    assert "BLE exchange failed:" not in caplog.text
    assert "BLE response validation failed:" not in caplog.text


@pytest.mark.parametrize("rejection", ["encrypted_length", "modbus_function", "crc"])
async def test_invalid_reply_logs_validation_reason_without_private_contents(
    connected_ble_client, ble_gatt, caplog, rejection
):
    """A rejected reply must retain its safe reason and original error without exposing bytes."""
    # 1. A notification contains synthetic data with one invalid frame or response field.
    caplog.set_level(logging.DEBUG, logger=client_module.__name__)
    private_reply = b"private-payload!"
    notification = private_reply
    if rejection != "encrypted_length":
        reply = (
            bytes.fromhex("010402abcd")
            if rejection == "modbus_function"
            else READ_REPLY
        )
        notification = connected_ble_client._build_frame(reply)
    if rejection == "crc":
        # Corrupt only the checksum, preserving the token and padding.
        plaintext = bytearray(connected_ble_client._decrypt(notification))
        plaintext[20 + len(READ_REPLY)] ^= 1
        notification = connected_ble_client._encrypt(bytes(plaintext))

    async def invalid_reply(*args, **kwargs):
        callback = ble_gatt.start_notify.await_args.args[1]
        callback(None, bytearray(notification))

    ble_gatt.write_gatt_char.side_effect = invalid_reply
    # 2. The same protocol rejection reaches the caller after confirmed cleanup.
    with pytest.raises(MczBleProtocolError) as raised:
        await connected_ble_client.read_registers(0, 1)
    # 3. Only the fixed reason and response size are recorded, never contents.
    expected_reason = (
        "Unexpected Modbus response function"
        if rejection == "modbus_function"
        else "Invalid encrypted BLE response frame"
    )
    assert str(raised.value) == expected_reason
    assert raised.value.diagnostic_reason == str(raised.value)
    assert f"reason={expected_reason}" in caplog.text
    if rejection == "modbus_function":
        assert "phase=response_validation" in caplog.text
    elif rejection == "crc":
        assert "BLE frame rejected: CRC mismatch" in caplog.text
    else:
        assert "notification_bytes=16" in caplog.text
        assert "BLE frame rejected: invalid encrypted length" in caplog.text
    assert private_reply.decode() not in caplog.text
    assert private_reply.hex() not in caplog.text
    ble_gatt.write_gatt_char.assert_awaited_once()
    ble_gatt.disconnect.assert_awaited_once()
    assert not connected_ble_client.owns_connection


async def test_cleanup_failure_does_not_mask_setup_error_or_allow_another_connection(
    ble_device, ble_gatt, ble_connector, caplog
):
    """Preserve the original failure while keeping failed cleanup visible and blocking another session."""
    # 1. Subscription fails and the first disconnect attempt also fails.
    client = MczBleClient()
    ble_gatt.start_notify.side_effect = RuntimeError("subscription failed")
    ble_gatt.disconnect.side_effect = BleakError("cleanup failed")
    # 2. Report the original error; a new connect must not hide an unreleased old client.
    with pytest.raises(RuntimeError, match="subscription failed"):
        await client.connect(ble_device)
    with pytest.raises(MczBleConnectionError, match="previous"):
        await client.connect(ble_device)
    # 3. Cleanup can be retried explicitly, never by repeating an exchange.
    assert "cleanup failed" in caplog.text
    ble_gatt.disconnect.side_effect = None
    await client.disconnect()
    assert client._closing_client is None
    assert not client.is_connected


@pytest.mark.parametrize("confirmation", ["callback", "backend"])
async def test_failed_disconnect_accepts_confirmed_closed_client(
    connected_ble_client, ble_gatt, ble_connector, confirmation, caplog
):
    """A failed remote request must not retain ownership after the same backend confirms release."""
    # 1. The proxy loses its API connection, but settles its BLE state in finally.
    disconnected = ble_connector.await_args.kwargs["disconnected_callback"]

    async def disconnect():
        try:
            raise BleakError("Proxy transport closed")
        finally:
            ble_gatt.is_connected = False
            if confirmation == "callback":
                disconnected(ble_gatt)

    ble_gatt.disconnect.side_effect = disconnect
    # 2. Run real explicit cleanup, including the detached session's callback.
    await connected_ble_client.disconnect()
    # 3. Backend release, not the failed request, decides physical ownership.
    assert not connected_ble_client.owns_connection
    assert not connected_ble_client.is_connected
    assert "cleanup failed" not in caplog.text


async def test_proxy_backend_finally_confirms_release_despite_api_failure(
    connected_ble_client, ble_gatt, ble_connector
):
    """The optional proxy backend's real disconnect lifecycle must not pin an already released session."""
    backend_module = pytest.importorskip("bleak_esphome.backend.client")
    # 1. Retain the real backend's disconnect/callback logic, replacing only its API transport.
    backend = backend_module.ESPHomeClient.__new__(backend_module.ESPHomeClient)
    backend._loop = asyncio.get_running_loop()
    backend._client = Mock()
    backend._client.bluetooth_device_disconnect = AsyncMock(
        side_effect=backend_module.APIConnectionError("Synthetic proxy transport loss")
    )
    backend._is_connected = True
    backend._notify_cancels = {}
    backend._disconnect_callbacks = set()
    backend._bluetooth_device = Mock()
    backend._address_as_int = 0
    backend._cancel_connection_state = None
    backend._description = "Synthetic proxy"
    disconnected = ble_connector.await_args.kwargs["disconnected_callback"]
    backend._disconnected_callback = lambda: disconnected(ble_gatt)
    ble_gatt.disconnect.side_effect = backend.disconnect

    # 2. The actual backend settles state in finally while rethrowing its API failure.
    with patch.object(
        type(ble_gatt),
        "is_connected",
        PropertyMock(side_effect=lambda: backend.is_connected),
        create=True,
    ):
        await connected_ble_client.disconnect()
        assert not backend.is_connected
        assert not connected_ble_client.owns_connection
    # 3. No second request or connection was manufactured to recover ownership.
    backend._client.bluetooth_device_disconnect.assert_awaited_once()
    ble_gatt.disconnect.side_effect = None


async def test_late_closing_callback_cannot_release_a_replacement_session(
    connected_ble_client, ble_gatt, ble_connector, ble_device
):
    """A delayed close can settle its own failed cleanup, never a later client's ownership."""
    # 1. Failed cleanup initially leaves a genuinely uncertain old connection.
    disconnected = ble_connector.await_args.kwargs["disconnected_callback"]
    ble_gatt.disconnect.side_effect = BleakError("Still connected")
    with pytest.raises(BleakError, match="Still connected"):
        await connected_ble_client.disconnect()
    assert connected_ble_client.owns_connection

    # 2. The old backend later reports disconnection after protocol detachment.
    ble_gatt.is_connected = False
    disconnected(ble_gatt)
    assert not connected_ble_client.owns_connection
    replacement = Mock()
    replacement.is_connected = True
    replacement.services = ble_gatt.services
    replacement.start_notify = AsyncMock()
    replacement.stop_notify = AsyncMock()

    async def disconnect_replacement():
        replacement.is_connected = False

    replacement.disconnect = AsyncMock(side_effect=disconnect_replacement)
    ble_connector.return_value = replacement
    await connected_ble_client.connect(ble_device)

    # 3. A duplicate old callback cannot detach the new ready session.
    disconnected(ble_gatt)
    assert connected_ble_client.is_connected
    assert connected_ble_client.owns_connection
    replacement.disconnect.side_effect = BleakError("Replacement still connected")
    with pytest.raises(BleakError, match="Replacement"):
        await connected_ble_client.disconnect()
    disconnected(ble_gatt)
    assert connected_ble_client.owns_connection
    replacement.disconnect.side_effect = disconnect_replacement
    await connected_ble_client.disconnect()


@pytest.mark.parametrize("cancel", [False, True])
async def test_confirmed_disconnect_still_joins_its_cleanup_task(
    connected_ble_client, ble_gatt, ble_connector, ble_device, cancel
):
    """A callback may confirm release before disconnect returns; admission still waits for joined cleanup."""
    # 1. The backend reports release but its bounded disconnect coroutine is still finishing.
    reported, finish = asyncio.Event(), asyncio.Event()
    disconnected = ble_connector.await_args.kwargs["disconnected_callback"]

    async def disconnect():
        ble_gatt.is_connected = False
        disconnected(ble_gatt)
        reported.set()
        await finish.wait()
        raise BleakError("Request ended after release")

    ble_gatt.disconnect.side_effect = disconnect
    stopping = asyncio.create_task(connected_ble_client.disconnect())
    await reported.wait()
    try:
        # 2. Neither direct connect nor ownership consumers can overtake active cleanup.
        assert connected_ble_client.owns_connection
        with pytest.raises(MczBleConnectionError, match="previous"):
            await connected_ble_client.connect(ble_device)
        if cancel:
            stopping.cancel()
            await asyncio.sleep(0)
            assert not stopping.done()
    finally:
        finish.set()
        if cancel:
            with pytest.raises(asyncio.CancelledError):
                await stopping
        else:
            await stopping
    # 3. Only completed cleanup releases admission.
    assert not connected_ble_client.owns_connection


@pytest.mark.parametrize("operation", ["read", "write"])
@pytest.mark.parametrize("error", [TimeoutError, asyncio.CancelledError])
async def test_failed_exchange_keeps_original_error_after_confirmed_cleanup(
    connected_ble_client, ble_gatt, ble_connector, operation, error
):
    """Confirmed disconnection ends ownership, not the original request's uncertain outcome."""
    # 1. The request times out and proxy cleanup reports release despite an API error.
    disconnected = ble_connector.await_args.kwargs["disconnected_callback"]

    async def disconnect():
        ble_gatt.is_connected = False
        disconnected(ble_gatt)
        raise BleakError("Transport gone")

    ble_gatt.disconnect.side_effect = disconnect
    # 2. Reads and commands both fail without replaying or fabricating a response.
    with (
        patch.object(
            connected_ble_client, "_exchange", AsyncMock(side_effect=error)
        ) as exchange,
        pytest.raises(error),
    ):
        if operation == "read":
            await connected_ble_client.read_registers(800, 1)
        else:
            await connected_ble_client.write_register(1019, 4)
    # 3. Cleanup cannot turn the command into success or pin a released connection.
    exchange.assert_awaited_once()
    assert not connected_ble_client.owns_connection
    assert not connected_ble_client.is_connected


async def test_disconnect_during_subscription_is_not_success(
    ble_device, ble_gatt, ble_connector
):
    """A lost connection during setup must not leave the client reporting that it is ready."""

    # 1. The backend reports a disconnect while its subscription is being installed.
    def disconnected(*args):
        ble_connector.await_args.kwargs["disconnected_callback"](ble_gatt)

    ble_gatt.start_notify.side_effect = disconnected
    client = MczBleClient()
    # 2. The connection attempt cannot report success.
    with pytest.raises(MczBleConnectionError, match="notification setup"):
        await client.connect(ble_device)
    # 3. No ready session or automatic reconnect remains.
    assert not client.is_connected
    ble_connector.assert_awaited_once()
    ble_gatt.disconnect.assert_awaited_once()


@pytest.mark.parametrize("recover", [False, True])
async def test_real_retry_connector_has_bounded_connection_retries(
    ble_device, ble_gatt, monkeypatch, recover
):
    """Retain the real connector's retry behavior without allowing it to retry device commands."""
    import bleak_retry_connector

    # 1. Only the underlying GATT connect method fails transiently; use the real retry loop.
    clients = []

    def remember(client):
        clients.append(client)

    monkeypatch.setattr(
        bleak_retry_connector, "get_connected_devices", AsyncMock(return_value=[])
    )
    monkeypatch.setattr(
        bleak_retry_connector,
        "_has_valid_services_in_cache",
        AsyncMock(return_value=False),
    )
    monkeypatch.setattr(bleak_retry_connector, "wait_for_disconnect", AsyncMock())
    connect = AsyncMock(
        side_effect=(
            [TimeoutError(), BleakError("connect failed"), None]
            if recover
            else BleakError("connect failed")
        )
    )
    disconnect = AsyncMock()
    monkeypatch.setattr(client_module._OwnedBleakClient, "connect", connect)
    monkeypatch.setattr(client_module._OwnedBleakClient, "disconnect", disconnect)
    # 2. Exercise the supported dependency, not a local replacement for its retry policy.
    if recover:
        result = await client_module.establish_connection(
            client_module._OwnedBleakClient,
            ble_device,
            "MCZ",
            max_attempts=3,
            timeout=20.0,
            on_created=remember,
        )
        assert result is clients[0]
        await result.disconnect()
    else:
        with pytest.raises(BleakError, match="Failed to connect"):
            await client_module.establish_connection(
                client_module._OwnedBleakClient,
                ble_device,
                "MCZ",
                max_attempts=3,
                timeout=20.0,
                on_created=remember,
            )
    # 3. Exactly three bounded establishment attempts occurred, with no register exchange.
    assert connect.await_count == 3
    assert connect.await_args.kwargs["timeout"] >= 10


async def test_connection_uses_new_gatt_client_and_newly_resolved_device_each_time(
    ble_device, monkeypatch, ble_gatt
):
    """Each explicit reconnection must accept the owner's current adapter-specific device."""
    # 1. Substitute GATT itself, but keep the tracked-client factory and actual connector.
    import bleak_retry_connector

    created = []
    devices = []

    async def connected(client, **kwargs):
        client._test_connected = True
        created.append(client)

    async def disconnected(client):
        client._test_connected = False

    original_init = client_module._OwnedBleakClient.__init__

    def initialize(client, device, **kwargs):
        devices.append(device)
        original_init(client, device, **kwargs)

    monkeypatch.setattr(
        bleak_retry_connector, "get_connected_devices", AsyncMock(return_value=[])
    )
    monkeypatch.setattr(client_module._OwnedBleakClient, "__init__", initialize)
    monkeypatch.setattr(client_module._OwnedBleakClient, "connect", connected)
    monkeypatch.setattr(client_module._OwnedBleakClient, "disconnect", disconnected)
    monkeypatch.setattr(
        client_module._OwnedBleakClient,
        "is_connected",
        property(lambda client: client._test_connected),
    )
    monkeypatch.setattr(client_module._OwnedBleakClient, "start_notify", AsyncMock())
    monkeypatch.setattr(client_module._OwnedBleakClient, "stop_notify", AsyncMock())
    monkeypatch.setattr(
        client_module._OwnedBleakClient,
        "services",
        property(lambda client: ble_gatt.services),
    )
    monkeypatch.setattr(
        bleak_retry_connector,
        "_has_valid_services_in_cache",
        AsyncMock(return_value=False),
    )
    client = MczBleClient()
    # 2. Connect, disconnect, then use a fresh device resolved through a different adapter.
    await client.connect(ble_device)
    with pytest.raises(MczBleConnectionError):
        await client.connect(ble_device)
    await client.disconnect()
    replacement = BLEDevice(
        ble_device.address,
        None,
        {"source": "other-proxy", "path": "/org/bluez/hci1/dev_AA_BB_CC_DD_EE_FF"},
    )
    await client.connect(replacement)
    await client.disconnect()
    # 3. Both connections used fresh Bleak clients; no stale device object was cached.
    assert len(created) == 2
    assert created[0] is not created[1]
    assert devices == [ble_device, replacement]


@pytest.mark.parametrize("stage", ["connect", "subscribe"])
@pytest.mark.parametrize("cancel", [False, True])
async def test_hung_setup_is_bounded_and_cancelled_setup_is_cleaned_up(
    ble_device, ble_gatt, monkeypatch, stage, cancel
):
    """Timeouts and cancellation release even a client created before the connector returned."""
    # 1. Retain the created client, then block either establishment or subscription.
    started = asyncio.Event()

    async def hang(*args, **kwargs):
        started.set()
        await asyncio.Event().wait()

    async def establish(*args, **kwargs):
        kwargs["on_created"](ble_gatt)
        if stage == "connect":
            await hang()
        return ble_gatt

    monkeypatch.setattr(client_module, "establish_connection", establish)
    monkeypatch.setattr(client_module, "_CONNECT_TIMEOUT", 0.02 if not cancel else 60)
    monkeypatch.setattr(client_module, "_SUBSCRIBE_TIMEOUT", 0.01 if not cancel else 10)
    if stage == "subscribe":
        ble_gatt.start_notify.side_effect = hang
    client = MczBleClient()
    # 2. Stop a hung operation by deadline or caller cancellation.
    task = asyncio.create_task(client.connect(ble_device))
    await started.wait()
    if cancel:
        task.cancel()
    with pytest.raises(asyncio.CancelledError if cancel else TimeoutError):
        await task
    # 3. The known partial client was still disconnected, not abandoned inside the connector.
    assert not client.is_connected
    assert client._connect_task is None
    assert client._cleanup_task is None
    ble_gatt.disconnect.assert_awaited_once()


async def test_explicit_stop_cancels_connection_in_progress(
    ble_device, ble_gatt, ble_connector
):
    """Unload-compatible stop must not wait for a long connection attempt or leave a client behind."""
    # 1. GATT connected but notification setup is still pending.
    started = asyncio.Event()

    async def subscribe(*args):
        started.set()
        await asyncio.Event().wait()

    ble_gatt.start_notify.side_effect = subscribe
    client = MczBleClient()
    opening = asyncio.create_task(client.connect(ble_device))
    await started.wait()
    # 2. Explicitly stop before setup is ready.
    await client.disconnect()
    with pytest.raises(asyncio.CancelledError):
        await opening
    # 3. Cleanup completed once and no automatic attempt was scheduled.
    assert not client.is_connected
    ble_gatt.disconnect.assert_awaited_once()
    ble_connector.assert_awaited_once()


async def test_intentional_disconnect_ignores_backend_callback_and_is_idempotent(
    ble_device, ble_gatt, ble_connector
):
    """Intentional shutdown cannot be mistaken for a request to reconnect."""
    # 1. A callback records unexpected disconnects only.
    callback = Mock()
    client = MczBleClient(callback)
    await client.connect(ble_device)
    ble_gatt.disconnect.side_effect = lambda: ble_connector.await_args.kwargs[
        "disconnected_callback"
    ](ble_gatt)
    # 2. Stop twice, including a backend callback during the first disconnect.
    await client.disconnect()
    await client.disconnect()
    # 3. No owner callback or duplicate GATT shutdown happened.
    callback.assert_not_called()
    ble_gatt.disconnect.assert_awaited_once()


async def test_unexpected_disconnect_notifies_once_and_ignores_stale_sessions(
    ble_device, ble_gatt, ble_connector
):
    """Old backend callbacks cannot disconnect a newer session, even with the same backend object."""
    # 1. The owner is notified once when the first physical session is lost.
    owner = Mock()
    client = MczBleClient(owner)
    await client.connect(ble_device)
    old_callback = ble_connector.await_args.kwargs["disconnected_callback"]
    old_callback(Mock())
    assert client.is_connected
    old_callback(ble_gatt)
    old_callback(ble_gatt)
    owner.assert_called_once_with(client)
    assert not client.is_connected
    # 2. Explicitly open another session, then deliver that old callback again.
    await client.connect(ble_device)
    old_callback(ble_gatt)
    # 3. The current session survives and no reconnection was triggered implicitly.
    assert client.is_connected
    owner.assert_called_once()
    assert ble_connector.await_count == 2
    await client.disconnect()


@pytest.mark.parametrize("intentional", [False, True])
async def test_disconnect_wakes_pending_request_immediately(
    connected_ble_client, ble_gatt, ble_connector, intentional
):
    """A waiting operation must fail on disconnect instead of waiting for its reply timeout."""
    # 1. A request has been submitted and is waiting for its response.
    client = connected_ble_client
    sent = asyncio.Event()
    ble_gatt.write_gatt_char.side_effect = lambda *args, **kwargs: sent.set()
    task = asyncio.create_task(client._request(READ_REQUEST))
    await sent.wait()
    # 2. Lose the session deliberately or through the backend.
    if intentional:
        await client.disconnect()
    else:
        ble_connector.await_args.kwargs["disconnected_callback"](ble_gatt)
    with pytest.raises(MczBleConnectionError, match="disconnected during request"):
        await task
    # 3. No pending slot or connection survives the lost session.
    assert client._pending is None
    assert not client.is_connected
    ble_gatt.write_gatt_char.assert_awaited_once()


async def test_backend_disconnect_interrupts_a_hung_gatt_submission(
    connected_ble_client, ble_gatt, ble_connector
):
    """A disconnected backend must release the request even when its GATT write never returns."""
    # 1. GATT is blocked inside write submission, before the normal response wait.
    client = connected_ble_client
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def hang(*args, **kwargs):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    ble_gatt.write_gatt_char.side_effect = hang
    request = asyncio.create_task(client.write_register(0, 1))
    await started.wait()
    # 2. Lose the physical session; no request timeout needs to elapse.
    ble_connector.await_args.kwargs["disconnected_callback"](ble_gatt)
    with pytest.raises(MczBleConnectionError, match="disconnected during request"):
        await asyncio.wait_for(request, timeout=1)
    # 3. The hung submission was cancelled and drained, not left as a background task.
    assert cancelled.is_set()
    assert client._pending is None
    assert not client.is_connected


async def test_cancelled_queued_request_does_not_abort_active_request(
    connected_ble_client, ble_gatt
):
    """Cancelling a caller that has not sent anything must not invalidate another caller's exchange."""
    # 1. The first request owns the response slot; a second request waits for the lock.
    client = connected_ble_client
    sent = asyncio.Event()
    ble_gatt.write_gatt_char.side_effect = lambda *args, **kwargs: sent.set()
    first = asyncio.create_task(client.read_registers(0, 1))
    await sent.wait()
    second = asyncio.create_task(client.write_register(0, 1))
    await asyncio.sleep(0)
    # 2. Cancel only the queued caller, then answer the first request.
    second.cancel()
    with pytest.raises(asyncio.CancelledError):
        await second
    callback = ble_gatt.start_notify.await_args.args[1]
    callback(None, bytearray(client._build_frame(READ_REPLY)))
    # 3. The unsent command did not disconnect the active session or send a write.
    assert await first == [0xABCD]
    assert client.is_connected
    ble_gatt.write_gatt_char.assert_awaited_once()


async def test_request_without_an_explicit_connection_is_rejected():
    """A register operation must not implicitly connect, discover or return dummy values."""
    # 1. Merely constructing the client does not allocate Bluetooth resources.
    client = MczBleClient()
    # 2. Requests without an explicit connection fail with a typed connection error.
    with pytest.raises(MczBleConnectionError, match="disconnected"):
        await client.read_registers(0, 1)
    # 3. Stopping an unused client is safe and leaves no pending work.
    await client.disconnect()
    assert not client.is_connected
    assert client._pending is None


@pytest.mark.parametrize(
    "pdu",
    [READ_REQUEST, WRITE_REQUEST, bytes.fromhex("0110038400050a010107ec000005000101")],
    ids=["read", "single_write", "calendar"],
)
@pytest.mark.parametrize("cancel", [False, True])
@pytest.mark.parametrize("hang_in_gatt", [False, True])
async def test_ambiguous_exchange_discards_session_and_late_notifications(
    connected_ble_client,
    ble_device,
    ble_gatt,
    ble_connector,
    ble_reply,
    pdu,
    cancel,
    hang_in_gatt,
):
    """A timeout/cancelled write or read requires a fresh session; late old replies cannot complete it."""
    # 1. Submit once, optionally hang in GATT itself, and retain the old subscription callback.
    client = connected_ble_client
    old_callback = ble_gatt.start_notify.await_args.args[1]
    sent = asyncio.Event()

    async def waiting(*args, **kwargs):
        old_callback(None, bytearray(b"##\x02\x01partial"))
        sent.set()
        if hang_in_gatt:
            await asyncio.Event().wait()

    ble_gatt.write_gatt_char.side_effect = waiting
    first = asyncio.create_task(client._request(pdu, timeout=0.01 if not cancel else 8))
    await sent.wait()
    if cancel:
        first.cancel()
    with pytest.raises(asyncio.CancelledError if cancel else TimeoutError):
        await first
    assert not client.is_connected
    assert client._pending is None
    assert client._fragments == []
    assert ble_gatt.write_gatt_char.await_count == 1
    with pytest.raises(MczBleConnectionError):
        await client.read_registers(0, 1)

    # 2. Only explicit reconnection allows another request, using a new notification session.
    await client.connect(ble_device)
    current_callback = ble_gatt.start_notify.await_args.args[1]
    sent.clear()
    ble_gatt.write_gatt_char.side_effect = lambda *args, **kwargs: sent.set()
    second = asyncio.create_task(client.read_registers(0, 1))
    await sent.wait()
    old_callback(None, bytearray(client._build_frame(READ_REPLY)))
    assert not second.done()
    assert client._pending is not None
    assert not client._pending.done()
    current_callback(None, bytearray(client._build_frame(READ_REPLY)))
    # 3. The fresh response alone completes the request, with no automatic resubmission.
    assert await second == [0xABCD]
    assert ble_gatt.write_gatt_char.await_count == 2
    assert ble_connector.await_count == 2


async def test_queued_requests_cannot_cross_a_reconnection(
    connected_ble_client, ble_device, ble_gatt, ble_reply
):
    """Calls queued under an old session cannot silently run against a new connection."""
    # 1. Hold the request lock, then queue an exchange in the old session.
    client = connected_ble_client
    await client._request_lock.acquire()
    queued = asyncio.create_task(client.read_registers(0, 1))
    await asyncio.sleep(0)
    # 2. Explicit stop detaches the old session; reconnection must wait for old work.
    await client.disconnect()
    with pytest.raises(MczBleConnectionError):
        await client.connect(ble_device)
    client._request_lock.release()
    with pytest.raises(MczBleConnectionError):
        await queued
    # 3. A separately submitted operation can use a fresh session afterward.
    await client.connect(ble_device)
    ble_reply(client, READ_REPLY)
    assert await client.read_registers(0, 1) == [0xABCD]
    ble_gatt.write_gatt_char.assert_awaited_once()


async def test_requests_are_serialized_without_repeating_writes(
    connected_ble_client, ble_gatt
):
    """The single notification response slot must never serve two simultaneous commands."""
    # 1. Two write requests are submitted before the first one has a response.
    client = connected_ble_client
    sent = asyncio.Event()
    ble_gatt.write_gatt_char.side_effect = lambda *args, **kwargs: sent.set()
    first = asyncio.create_task(client.write_register(0, 0x1234))
    await sent.wait()
    second = asyncio.create_task(client.write_register(0, 0x5678))
    await asyncio.sleep(0)
    assert ble_gatt.write_gatt_char.await_count == 1
    notify = ble_gatt.start_notify.await_args.args[1]
    # 2. Answer the first request before permitting the second GATT write.
    sent.clear()
    notify(None, bytearray(client._build_frame(WRITE_REQUEST)))
    await first
    await sent.wait()
    notify(None, bytearray(client._build_frame(bytes.fromhex("010600005678"))))
    await second
    # 3. There were exactly two serialized writes, with no retries.
    assert ble_gatt.write_gatt_char.await_count == 2


@pytest.mark.parametrize("address,value", [(1022, 1), (1003, 4)])
async def test_information_and_setting_write_share_one_serialized_connection(
    connected_ble_client, ble_gatt, address, value
):
    """An hourly information response cannot be mistaken for the acknowledgment of an eco or power-level command."""
    # 1. A full information read is pending when the setting command enters the same client.
    client = connected_ble_client
    sent = asyncio.Event()
    ble_gatt.write_gatt_char.side_effect = lambda *args, **kwargs: sent.set()
    information = asyncio.create_task(client.read_registers(108, 92))
    await sent.wait()
    command = asyncio.create_task(client.write_register(address, value))
    await asyncio.sleep(0)
    assert ble_gatt.write_gatt_char.await_count == 1
    notify = ble_gatt.start_notify.await_args.args[1]

    # 2. Complete every information fragment before accepting the separate command echo.
    frame = client._build_frame(b"\x01\x03\xb8" + b"\x00\x01" * 92)
    parts = [frame[index : index + 32] for index in range(0, len(frame), 32)]
    sent.clear()
    for index, part in enumerate(parts, 1):
        notify(None, bytearray(b"##" + bytes([len(parts), index]) + part))
    assert await information == [1] * 92
    await sent.wait()
    echo = b"\x01\x06" + address.to_bytes(2, "big") + value.to_bytes(2, "big")
    notify(None, bytearray(client._build_frame(echo)))
    await command

    # 3. The same physical link submitted each operation once and kept their responses separate.
    assert ble_gatt.write_gatt_char.await_count == 2
    assert client.is_connected


@pytest.mark.parametrize(
    "calendar,limit",
    [(False, 20), (False, 31), (False, 32), (True, 32), (True, 47), (True, 48)],
)
async def test_negotiated_write_limit_never_causes_invented_outbound_fragmentation(
    connected_ble_client, ble_gatt, ble_reply, calendar, limit
):
    """Reject adapters that cannot send the complete read or larger calendar frame, never split it."""
    # 1. Calendar commits need 48 bytes even when an adapter can send a 32-byte read.
    client = connected_ble_client
    ble_gatt.services.get_characteristic.return_value.max_write_without_response_size = limit
    ble_reply(client, bytes.fromhex("011003840005") if calendar else READ_REPLY)
    frame_size = 48 if calendar else 32
    request = (
        client.write_registers(900, (0x0101, 2028, 0, 0x0500, 0x0101))
        if calendar
        else client.read_registers(0, 1)
    )
    # 2. Reject insufficient GATT capacity before any write, or send one intact frame.
    if limit < frame_size:
        with pytest.raises(MczBleConfigurationError, match="Outbound fragmentation"):
            await request
        ble_gatt.write_gatt_char.assert_not_awaited()
        assert not client.is_connected
    else:
        result = await request
        assert result == (None if calendar else [0xABCD])
        ble_gatt.write_gatt_char.assert_awaited_once()
        assert len(ble_gatt.write_gatt_char.await_args.args[1]) == frame_size
    # 3. No frame has been broken into unverified chunks or retried.


async def test_missing_write_characteristic_is_explicit(connected_ble_client, ble_gatt):
    """A wrong or incomplete GATT service cannot turn into a successful register operation."""
    # 1. The connected service list contains no MCZ write characteristic.
    ble_gatt.services.get_characteristic.return_value = None
    # 2. Attempt a low-level write.
    with pytest.raises(MczBleConfigurationError, match="characteristic is missing"):
        await connected_ble_client.write_register(0, 1)
    # 3. Nothing was sent and the unusable session was closed.
    ble_gatt.write_gatt_char.assert_not_awaited()
    assert not connected_ble_client.is_connected


@pytest.mark.parametrize("failure", ["write", "disconnect-and-write"])
async def test_gatt_failure_never_repeats_a_possibly_executed_write(
    connected_ble_client, ble_gatt, ble_connector, failure
):
    """A backend error may occur after execution; fail once without retrying or leaking a future."""
    # 1. GATT raises, possibly just after its disconnect callback failed the response slot.
    client = connected_ble_client

    def failed(*args, **kwargs):
        if failure == "disconnect-and-write":
            ble_connector.await_args.kwargs["disconnected_callback"](ble_gatt)
        raise BleakError("write failed")

    ble_gatt.write_gatt_char.side_effect = failed
    # 2. A write failure must remain visible to the caller.
    with pytest.raises(BleakError, match="write failed"):
        await client.write_register(0, 1)
    # 3. No pending exception, connection or retry remains.
    assert client._pending is None
    assert not client.is_connected
    ble_gatt.write_gatt_char.assert_awaited_once()


@pytest.mark.parametrize(
    "error",
    [BleakError("unsubscribe failed"), RuntimeError("unexpected unsubscribe error")],
)
async def test_unsubscribe_failure_still_disconnects(
    connected_ble_client, ble_gatt, error
):
    """Even an unexpected subscription-cleanup failure must not skip physical disconnect."""
    # 1. The subscription cannot be stopped normally.
    ble_gatt.stop_notify.side_effect = error
    # 2. Explicit shutdown still executes physical disconnect in its finally path.
    if isinstance(error, BleakError):
        await connected_ble_client.disconnect()
    else:
        with pytest.raises(RuntimeError, match="unsubscribe"):
            await connected_ble_client.disconnect()
    # 3. Nothing reports a ready session; retrying cleanup remains possible when required.
    assert not connected_ble_client.is_connected
    ble_gatt.disconnect.assert_awaited_once()
    ble_gatt.stop_notify.side_effect = None


async def test_cancelled_disconnect_finishes_bounded_cleanup(
    connected_ble_client, ble_gatt
):
    """Caller cancellation must not abandon an already-started physical disconnect."""
    # 1. Hold physical disconnect long enough for the shutdown caller to be cancelled.
    started = asyncio.Event()
    release = asyncio.Event()

    async def disconnect():
        started.set()
        await release.wait()

    ble_gatt.disconnect.side_effect = disconnect
    # 2. Cancel the outer caller, then allow its shielded cleanup to finish.
    stopping = asyncio.create_task(connected_ble_client.disconnect())
    await started.wait()
    stopping.cancel()
    await asyncio.sleep(0)
    assert not stopping.done()
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await stopping
    # 3. Cancellation propagated only after the actual backend was closed.
    assert connected_ble_client._cleanup_task is None
    assert connected_ble_client._closing_client is None
    assert not connected_ble_client.is_connected


@pytest.mark.parametrize("stage", ["unsubscribe", "disconnect"])
async def test_hung_shutdown_is_bounded_and_can_be_retried(
    connected_ble_client, ble_gatt, monkeypatch, stage
):
    """Explicit stop must finish or fail on a deadline, not hang indefinitely during unload."""

    # 1. One backend cleanup operation hangs.
    async def hang(*args):
        await asyncio.Event().wait()

    monkeypatch.setattr(client_module, "_DISCONNECT_TIMEOUT", 0.01)
    method = ble_gatt.stop_notify if stage == "unsubscribe" else ble_gatt.disconnect
    method.side_effect = hang
    # 2. An unsubscribe timeout proceeds to disconnect; a disconnect timeout is explicit.
    if stage == "unsubscribe":
        await connected_ble_client.disconnect()
        assert connected_ble_client._closing_client is None
    else:
        with pytest.raises(TimeoutError):
            await connected_ble_client.disconnect()
        assert connected_ble_client._closing_client is ble_gatt
        method.side_effect = None
        await connected_ble_client.disconnect()
    # 3. Neither case leaves the protocol session available or starts automatic reconnection.
    assert not connected_ble_client.is_connected
    assert connected_ble_client._cleanup_task is None
