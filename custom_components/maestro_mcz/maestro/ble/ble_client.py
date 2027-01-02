"""Explicit GATT exchanges using the existing MCZ encrypted Modbus wire format.

The owner supplies a freshly resolved connectable BLEDevice on each connection.
No scanning, decoding into feature values, reconnect policy or HA setup lives
here. Notifications are replies, not unsolicited telemetry. Connecting can
suppress the stove's normal Cloud publications: disconnect when finished.
"""

from __future__ import annotations

import asyncio
import logging
import struct
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, cast

from bleak import BleakClient
from bleak.backends import BleakBackend
from bleak.backends.characteristic import BleakGATTCharacteristic
from bleak.backends.device import BLEDevice
from bleak.exc import BleakDBusError, BleakError
from bleak_retry_connector import establish_connection
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from habluetooth import HaBleakClientWrapper

if TYPE_CHECKING:
    from bleak.backends.bluezdbus.client import BleakClientBlueZDBus

_LOGGER = logging.getLogger(__name__)

# Fixed MCZ protocol material, not account credentials or per-stove secrets.
_KEY = bytes.fromhex("6e296b0bbb1d43f36e47f72e7b6f2e77")
_IV = bytes.fromhex("da1a557349f25c641b1a368af5b218a7")
_TOKEN = bytes.fromhex("31dd34512639377b05a2510de725fc75")
_CHAR_WRITE = "0000abf1-0000-1000-8000-00805f9b34fb"
_CHAR_NOTIFY = "0000abf2-0000-1000-8000-00805f9b34fb"
_COUNTER_START = 0x6A418000
_MODBUS_SLAVE = 0x01
_MAX_RESPONSE_BYTES = 288
_CONNECT_TIMEOUT = 60.0
_SUBSCRIBE_TIMEOUT = 10.0
_DISCONNECT_TIMEOUT = 10.0
_REQUEST_TIMEOUT = 8.0
_CAPACITY_TIMEOUT = 8.0
_SETUP_SETTLE_DELAY = 2.0
_MIN_FRAME_BYTES = 32


class MczBleConnectionError(BleakError):
    """A session is absent, changing, or unsuitable for MCZ exchanges."""


class MczBleProtocolError(BleakError):
    """A BLE response cannot satisfy the pending request.

    Only transport-owned validation messages explicitly opt into diagnostic logs;
    arbitrary exception text can contain private identifiers or reply contents.
    """

    def __init__(self, *args: object, safe_to_log: bool = False) -> None:
        super().__init__(*args)
        self.diagnostic_reason = str(self) if safe_to_log else None


class MczBleIdentityError(MczBleProtocolError):
    """A verified physical identity does not match the configured stove."""


class MczBleConfigurationError(MczBleProtocolError):
    """The configured device or GATT capabilities cannot support this connection."""


class MczBleAuthError(MczBleProtocolError):
    """BLE authentication was explicitly rejected, rather than a reply being malformed."""


class MczBleModbusError(MczBleProtocolError):
    """A well-formed Modbus exception, not an ambiguous transport failure."""

    def __init__(self, function: int, exception_code: int) -> None:
        self.function = function
        self.exception_code = exception_code
        super().__init__(
            f"Modbus exception {exception_code:#04x} for function {function:#04x}",
            safe_to_log=True,
        )


def ble_failure_reason(error: BaseException) -> str | None:
    """Expose opted-in validation text or recognized D-Bus names, never backend bodies."""
    if isinstance(error, MczBleProtocolError):
        return error.diagnostic_reason
    if isinstance(error, BleakDBusError) and error.dbus_error in (
        "org.bluez.Error.NotConnected",
        "org.bluez.Error.Failed",
        "org.bluez.Error.InProgress",
        "org.bluez.Error.NotPermitted",
        "org.bluez.Error.NotSupported",
        "org.freedesktop.DBus.Error.NoReply",
        "org.freedesktop.DBus.Error.Timeout",
    ):
        return error.dbus_error
    return None


def _backend_name(client: BleakClient | None) -> str:
    """Keep backend identification useful without exporting custom identifiers."""
    if client is None:
        return "unavailable"
    backend = client.backend_id
    return backend.name if isinstance(backend, BleakBackend) else "custom"


class _OwnedBleakClient(HaBleakClientWrapper):
    """Use HA route/allocation ownership and retain its client during interrupted setup."""

    def __init__(
        self,
        device: BLEDevice,
        *,
        on_created: Callable[[BleakClient], None],
        **kwargs: Any,
    ) -> None:
        super().__init__(device, **kwargs)
        on_created(self)


class MczBleClient:
    """Exchange encrypted Modbus RTU requests with one explicitly connected stove.

    The wire format and exchange rules are:

    * GATT service 0xABF0 exposes write characteristic 0xABF1 (write without
      response) and notification characteristic 0xABF2. "Without response"
      refers to the GATT write; the stove's Modbus reply arrives by notification.
    * The encrypted plaintext is [counter: 4 bytes, little-endian]
      [MCZ token: 16 bytes] [Modbus message] [CRC16: 2 bytes, little-endian].
      PKCS#7 pads this whole plaintext to an AES block boundary. Encryption is
      AES-128-CBC with the existing fixed MCZ protocol key and IV.
    * A Modbus message includes slave address 0x01 and function 0x03 (read
      holding registers), 0x06 (write one) or 0x10 (write contiguous registers). Register addresses,
      read counts and unsigned 16-bit values are big-endian. The Modbus CRC16
      covers the message, including slave/function, not the encrypted envelope.
    * A read reply supplies a byte count and exactly the requested register
      words. A single write echoes address/value; a contiguous write echoes its
      start address and exact word count, not the written data. A function
      with its high bit set carries a Modbus exception code, not a success.
    * Replies can be one encrypted notification or multiple notifications with
      [ASCII ##] [total fragments: 1 byte] [one-based index: 1 byte] [ciphertext].
      Assemble ordered pieces before decryption; fragment boundaries need not
      align with AES blocks. The maximum encrypted read reply is 288 bytes.
      Outbound frames remain single writes: no outbound fragment format has
      been established, so insufficient negotiated write capacity is an error.

    Only one request may await a notification reply at a time. The envelope's
    response-counter relationship is unconfirmed, so it is not used as a
    transaction ID. Timeout, cancellation,
    malformed replies or transport failures discard the session and disconnect;
    old subscription callbacks cannot answer a later session's request. A valid
    Modbus exception is a definite reply and need not discard the session.
    Exchanges, particularly potentially executed writes, are never retried.

    The owner must resolve a current connectable BLEDevice before each explicit
    connect and disconnect when done. Only establishment has bounded connector
    retries; there is no keep-connected policy, polling or automatic reconnect.
    Notifications are request responses, not evidence of unsolicited telemetry.
    Connecting BLE can suppress the stove's normal Cloud publications.
    """

    def __init__(
        self,
        disconnected_callback: Callable[[MczBleClient], None] | None = None,
    ) -> None:
        self._client: BleakClient | None = None
        self._session: object | None = None
        self._counter = _COUNTER_START
        self._pending: asyncio.Future[bytes] | None = None
        self._request_lock = asyncio.Lock()
        self._connect_task: asyncio.Task[None] | None = None
        self._cleanup_task: asyncio.Task[None] | None = None
        self._closing_client: BleakClient | None = None
        self._notifying_client: BleakClient | None = None
        self._disconnected_callback = disconnected_callback
        self._fragment_count = 0
        self._fragments: list[bytes] = []
        self._acquired_write_capacity: int | None = None

    @staticmethod
    def _encrypt(data: bytes) -> bytes:
        encryptor = Cipher(algorithms.AES(_KEY), modes.CBC(_IV)).encryptor()
        return encryptor.update(data) + encryptor.finalize()

    @staticmethod
    def _decrypt(data: bytes) -> bytes:
        decryptor = Cipher(algorithms.AES(_KEY), modes.CBC(_IV)).decryptor()
        return decryptor.update(data) + decryptor.finalize()

    @staticmethod
    def _crc16(data: bytes) -> int:
        crc = 0xFFFF
        for byte in data:
            crc ^= byte
            for _ in range(8):
                crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
        return crc

    def _build_frame(self, pdu: bytes) -> bytes:
        counter = self._counter
        self._counter = (counter + 1) & 0xFFFFFFFF
        plain = (
            struct.pack("<I", counter)
            + _TOKEN
            + pdu
            + struct.pack("<H", self._crc16(pdu))
        )
        padding = 16 - len(plain) % 16
        return self._encrypt(plain + bytes([padding]) * padding)

    def _parse_frame(self, ciphertext: bytes) -> bytes | None:
        """Validate padding, token and CRC without assuming a firmware counter echo."""
        if len(ciphertext) < 32 or len(ciphertext) % 16:
            _LOGGER.debug(
                "BLE frame rejected: invalid encrypted length (%s bytes)",
                len(ciphertext),
            )
            return None
        plain = self._decrypt(ciphertext)
        if plain[4:20] != _TOKEN:
            # Invalid reply content does not establish a permanent authentication rejection.
            raise MczBleProtocolError(
                "Unexpected token in BLE response", safe_to_log=True
            )
        padding = plain[-1]
        if not 1 <= padding <= 16 or plain[-padding:] != bytes([padding]) * padding:
            _LOGGER.debug("BLE frame rejected: invalid padding")
            return None
        body = plain[20:-padding]
        if len(body) < 4:
            _LOGGER.debug("BLE frame rejected: truncated plaintext")
            return None
        pdu, crc = body[:-2], body[-2:]
        if self._crc16(pdu) != struct.unpack("<H", crc)[0]:
            _LOGGER.debug("BLE frame rejected: CRC mismatch")
            return None
        return pdu

    def _reset_fragments(self) -> None:
        self._fragment_count = 0
        self._fragments.clear()

    def _assemble_response(self, raw: bytes) -> bytes | None:
        """Retain the verified ##, total-count, one-based-index fragment format."""
        if not raw.startswith(b"##"):
            if self._fragments:
                raise MczBleProtocolError(
                    "Unframed response interrupted BLE fragments", safe_to_log=True
                )
            if len(raw) > _MAX_RESPONSE_BYTES:
                raise MczBleProtocolError(
                    "BLE response exceeds Modbus frame limit", safe_to_log=True
                )
            return raw
        if len(raw) <= 4:
            raise MczBleProtocolError(
                "Incomplete BLE fragment header or payload", safe_to_log=True
            )
        count, index = raw[2:4]
        if not count or not 1 <= index <= count:
            raise MczBleProtocolError(
                "Invalid BLE fragment count or index", safe_to_log=True
            )
        if self._fragments:
            if count != self._fragment_count or index != len(self._fragments) + 1:
                raise MczBleProtocolError(
                    "Inconsistent or out-of-order BLE fragments", safe_to_log=True
                )
        elif index != 1:
            raise MczBleProtocolError(
                "BLE response did not start with fragment one", safe_to_log=True
            )
        else:
            self._fragment_count = count
        self._fragments.append(raw[4:])
        if sum(map(len, self._fragments)) > _MAX_RESPONSE_BYTES:
            raise MczBleProtocolError(
                "BLE fragments exceed Modbus frame limit", safe_to_log=True
            )
        if index != count:
            return None
        frame = b"".join(self._fragments)
        self._reset_fragments()
        return frame

    def _on_notify(self, session: object, _sender: object, raw: bytearray) -> None:
        if session is not self._session:
            return
        pending = self._pending
        if pending is None or pending.done():
            self._reset_fragments()
            return
        try:
            frame = self._assemble_response(bytes(raw))
            if frame is None:
                return
            pdu = self._parse_frame(frame)
            if pdu is None:
                raise MczBleProtocolError(
                    "Invalid encrypted BLE response frame", safe_to_log=True
                )
            pending.set_result(pdu)
        except MczBleProtocolError as error:
            _LOGGER.debug(
                "BLE response validation failed: reason=%s; notification_bytes=%s; "
                "fragments=%s/%s",
                ble_failure_reason(error) or "unavailable",
                len(raw),
                len(self._fragments),
                self._fragment_count,
            )
            self._reset_fragments()
            pending.set_exception(error)

    @staticmethod
    def _validate_response(request: bytes, response: bytes) -> None:
        if len(response) < 2:
            raise MczBleProtocolError("Truncated Modbus response", safe_to_log=True)
        if response[0] != _MODBUS_SLAVE:
            raise MczBleProtocolError(
                "Unexpected Modbus response slave", safe_to_log=True
            )
        function = request[1]
        if response[1] == function | 0x80:
            if len(response) != 3:
                raise MczBleProtocolError(
                    "Malformed Modbus exception response", safe_to_log=True
                )
            raise MczBleModbusError(function, response[2])
        if response[1] != function:
            raise MczBleProtocolError(
                "Unexpected Modbus response function", safe_to_log=True
            )
        if function == 0x06:
            if response != request:
                raise MczBleProtocolError(
                    "Modbus write address or value echo mismatch", safe_to_log=True
                )
        elif function == 0x10:
            if response != request[:6]:
                raise MczBleProtocolError(
                    "Modbus write address or count echo mismatch", safe_to_log=True
                )
        else:
            if len(response) < 3:
                raise MczBleProtocolError(
                    "Missing Modbus response byte count", safe_to_log=True
                )
            expected = int.from_bytes(request[4:6], "big") * 2
            if response[2] != expected or len(response) != expected + 3:
                raise MczBleProtocolError(
                    "Modbus response register count or length mismatch",
                    safe_to_log=True,
                )

    async def _request(self, pdu: bytes, timeout: float = _REQUEST_TIMEOUT) -> bytes:
        # A queued call belongs to the session at submission, not a later reconnect.
        session = self._session
        async with self._request_lock:
            client = self._client
            if not self.is_connected or client is None or session is not self._session:
                raise MczBleConnectionError(
                    "BLE stove is disconnected or its session changed"
                )
            pending: asyncio.Future[bytes] = asyncio.get_running_loop().create_future()
            self._pending = pending
            self._reset_fragments()
            answered = False
            started = asyncio.get_running_loop().time()
            phase = "preparing"
            capacity: int | None = None
            failure: BaseException | None = None
            try:
                frame = self._build_frame(pdu)
                characteristic = client.services.get_characteristic(_CHAR_WRITE)
                if characteristic is None:
                    raise MczBleConfigurationError(
                        "MCZ write characteristic is missing", safe_to_log=True
                    )
                capacity = max(
                    characteristic.max_write_without_response_size,
                    self._acquired_write_capacity or 0,
                )
                self._validate_write_capacity(capacity, len(frame))
                phase = "exchange"
                # Bound GATT submission too: its failure does not prove a write was not executed.
                async with asyncio.timeout(timeout):
                    response = await self._exchange(
                        client, characteristic, frame, pending
                    )
                try:
                    phase = "response_validation"
                    self._validate_response(pdu, response)
                except MczBleModbusError:
                    answered = True
                    raise
                answered = True
                return response
            except (BleakError, TimeoutError, asyncio.CancelledError) as error:
                failure = error
                raise
            finally:
                if not answered:
                    function = pdu[1] if len(pdu) >= 2 else None
                    register = None
                    word_count = None
                    if len(pdu) >= 6:
                        register = int.from_bytes(pdu[2:4], "big")
                        word_count = (
                            1 if function == 0x06 else int.from_bytes(pdu[4:6], "big")
                        )
                    _LOGGER.debug(
                        "BLE request failed: backend=%s; phase=%s; function=%s; "
                        "register=%s; word_count=%s; elapsed=%.3fs; write_capacity=%s; "
                        "error_type=%s; reason=%s",
                        _backend_name(client),
                        phase,
                        function,
                        register,
                        word_count,
                        asyncio.get_running_loop().time() - started,
                        capacity,
                        type(failure).__name__
                        if failure is not None
                        else "unavailable",
                        ble_failure_reason(failure) if failure is not None else None,
                    )
                self._pending = None
                self._reset_fragments()
                if not pending.done():
                    pending.cancel()
                elif not pending.cancelled():
                    pending.exception()
                if not answered:
                    # No verified counter correlation: discard the entire ambiguous session.
                    await self._close_after_failure(client, session)

    async def _exchange(
        self,
        client: BleakClient,
        characteristic: BleakGATTCharacteristic,
        frame: bytes,
        pending: asyncio.Future[bytes],
    ) -> bytes:
        """A lost session must wake the caller even if GATT submission is still blocked."""
        write = asyncio.create_task(
            client.write_gatt_char(characteristic, frame, response=False)
        )
        started = asyncio.get_running_loop().time()
        phase = "submitting"
        complete = False
        try:
            await asyncio.wait((write, pending), return_when=asyncio.FIRST_COMPLETED)
            if (
                not write.done()
                and pending.done()
                and not pending.cancelled()
                and pending.exception() is not None
            ):
                return pending.result()
            await write
            phase = "waiting_for_reply"
            response = await pending
            complete = True
            return response
        finally:
            if not complete:
                _LOGGER.debug(
                    "BLE exchange failed: phase=%s; elapsed=%.3fs; "
                    "submission_completed=%s; reply_done=%s; reply_cancelled=%s; "
                    "fragments=%s/%s; "
                    "fragment_bytes=%s",
                    phase,
                    asyncio.get_running_loop().time() - started,
                    phase == "waiting_for_reply",
                    pending.done(),
                    pending.cancelled(),
                    len(self._fragments),
                    self._fragment_count,
                    sum(map(len, self._fragments)),
                )
            if not write.done():
                write.cancel()
                await asyncio.gather(write, return_exceptions=True)
            elif not write.cancelled():
                write.exception()

    async def read_registers(self, reg: int, count: int) -> list[int]:
        """Read an exact holding-register block; never retry an exchange."""
        if (
            type(reg) is not int
            or type(count) is not int
            or not 0 <= reg <= 0xFFFF
            or not 1 <= count <= 125
            or reg + count > 0x10000
        ):
            raise ValueError("Invalid Modbus holding-register range")
        request = struct.pack(">BBHH", _MODBUS_SLAVE, 0x03, reg, count)
        response = await self._request(request)
        return list(struct.unpack(f">{count}H", response[3:]))

    async def write_register(self, reg: int, value: int) -> None:
        """Require the exact write echo; failure never triggers a repeated write."""
        if (
            type(reg) is not int
            or type(value) is not int
            or not 0 <= reg <= 0xFFFF
            or not 0 <= value <= 0xFFFF
        ):
            raise ValueError("Invalid Modbus register address or value")
        await self._request(struct.pack(">BBHH", _MODBUS_SLAVE, 0x06, reg, value))

    async def write_registers(self, reg: int, values: tuple[int, ...]) -> None:
        """Commit one contiguous block, requiring its exact address/count acknowledgment."""
        if (
            type(reg) is not int
            or not 0 <= reg <= 0xFFFF
            or not isinstance(values, tuple)
            or not 1 <= len(values) <= 123
            or reg + len(values) > 0x10000
            or any(
                type(value) is not int or not 0 <= value <= 0xFFFF for value in values
            )
        ):
            raise ValueError("Invalid Modbus multiple-register write")
        request = struct.pack(
            ">BBHHB", _MODBUS_SLAVE, 0x10, reg, len(values), len(values) * 2
        ) + struct.pack(f">{len(values)}H", *values)
        await self._request(request)

    async def connect(self, ble_device: BLEDevice) -> None:
        """Open one session with an owner-resolved device, without implicit scanning."""
        if not isinstance(ble_device, BLEDevice):
            raise TypeError("MCZ connection requires a resolved BLEDevice")
        if (
            self._client is not None
            or self._connect_task is not None
            or self._closing_client is not None
            or self._cleanup_task is not None
            or self._request_lock.locked()
        ):
            raise MczBleConnectionError("Disconnect the previous BLE session first")
        task = self._connect_task = asyncio.create_task(self._connect(ble_device))
        try:
            await task
        finally:
            self._connect_task = None

    async def _connect(self, device: BLEDevice) -> None:
        session = object()
        self._session = session
        created_client: BleakClient | None = None
        setup_complete = False
        phase = "connection"
        started = asyncio.get_running_loop().time()

        def remember_client(client: BleakClient) -> None:
            nonlocal created_client
            created_client = client

        def disconnected(client: BleakClient) -> None:
            self._on_disconnected(session, client)

        def notified(sender: object, raw: bytearray) -> None:
            self._on_notify(session, sender, raw)

        try:
            async with asyncio.timeout(_CONNECT_TIMEOUT):
                client = await establish_connection(
                    _OwnedBleakClient,
                    device,
                    device.name or device.address,
                    disconnected_callback=disconnected,
                    max_attempts=3,
                    timeout=20.0,
                    on_created=remember_client,
                )
                created_client = client
                self._client = client
                phase = "settling"
                await asyncio.sleep(_SETUP_SETTLE_DELAY)
                if not client.is_connected or self._session is not session:
                    raise MczBleConnectionError(
                        "BLE stove disconnected during connection settling"
                    )
                phase = "notification"
                async with asyncio.timeout(_SUBSCRIBE_TIMEOUT):
                    await client.start_notify(_CHAR_NOTIFY, notified)
                self._notifying_client = client
                if not client.is_connected or self._session is not session:
                    raise MczBleConnectionError(
                        "BLE stove disconnected during notification setup"
                    )
                phase = "write_capacity"
                await self._prepare_write_capacity(client, session)
                setup_complete = True
        except (BleakError, TimeoutError) as error:
            _LOGGER.warning(
                "BLE %s setup failed using backend %s (%s; reason=%s)",
                phase.replace("_", " "),
                _backend_name(created_client),
                type(error).__name__,
                ble_failure_reason(error) or "unavailable",
            )
            raise
        finally:
            if not setup_complete:
                _LOGGER.debug(
                    "BLE setup failure context: phase=%s; elapsed=%.3fs; subscribed=%s",
                    phase,
                    asyncio.get_running_loop().time() - started,
                    created_client is not None
                    and self._notifying_client is created_client,
                )
                await self._close_after_failure(created_client, session)

    async def _prepare_write_capacity(
        self, client: BleakClient, session: object
    ) -> None:
        """Confirm capacity after subscription but before the first identity request."""
        characteristic = client.services.get_characteristic(_CHAR_WRITE)
        if characteristic is None:
            raise MczBleConfigurationError(
                "MCZ write characteristic is missing", safe_to_log=True
            )
        capacity = characteristic.max_write_without_response_size
        if capacity == 20 and client.backend_id == BleakBackend.BLUEZ_DBUS:
            capacity = await self._acquire_bluez_write_capacity(
                client, characteristic, session
            )
            if capacity >= _MIN_FRAME_BYTES:
                self._acquired_write_capacity = capacity
        elif capacity < _MIN_FRAME_BYTES:
            try:
                async with asyncio.timeout(_CAPACITY_TIMEOUT):
                    while capacity < _MIN_FRAME_BYTES:
                        await asyncio.sleep(0.1)
                        if not client.is_connected or self._session is not session:
                            raise MczBleConnectionError(
                                "BLE session changed during write-capacity setup"
                            )
                        capacity = characteristic.max_write_without_response_size
            except TimeoutError as error:
                raise MczBleConfigurationError(
                    f"MCZ requires a {_MIN_FRAME_BYTES}-byte GATT write; this "
                    f"connection still reports {capacity}. "
                    "Outbound fragmentation is not implemented",
                    safe_to_log=True,
                ) from error
        self._validate_write_capacity(capacity, _MIN_FRAME_BYTES)

    @staticmethod
    def _validate_write_capacity(capacity: int, required: int) -> None:
        """Setup and each complete command enforce the same negotiated-size limit."""
        if capacity < required:
            raise MczBleConfigurationError(
                f"MCZ requires a {required}-byte GATT write; this "
                f"connection supports {capacity}. Outbound fragmentation is not implemented",
                safe_to_log=True,
            )

    async def _acquire_bluez_write_capacity(
        self,
        client: BleakClient,
        characteristic: BleakGATTCharacteristic,
        session: object,
    ) -> int:
        """Contain BlueZ's stale public capacity workaround at the selected backend.

        Bleak acquires the first writable characteristic and closes its descriptor.
        Verify that this is the MCZ command path before using its negotiated MTU;
        the characteristic's public capacity can remain 20 afterward.
        """
        backend = cast("BleakClientBlueZDBus", client._backend)
        services = backend.services
        if services is None:
            raise MczBleConfigurationError(
                "BlueZ service discovery has not completed", safe_to_log=True
            )
        selected = next(
            (
                candidate
                for candidate in services.characteristics.values()
                if "write-without-response" in candidate.properties
            ),
            None,
        )
        if (
            selected is None
            or selected.uuid != _CHAR_WRITE
            or selected.handle != characteristic.handle
        ):
            raise MczBleConfigurationError(
                "Cannot acquire BlueZ MTU through the MCZ write characteristic",
                safe_to_log=True,
            )
        async with asyncio.timeout(_CAPACITY_TIMEOUT):
            await backend._acquire_mtu()
        if (
            not client.is_connected
            or self._session is not session
            or client._backend is not backend
        ):
            raise MczBleConnectionError("BLE session changed during MTU acquisition")
        mtu = backend.mtu_size
        if type(mtu) is not int or mtu < 23:
            raise MczBleConfigurationError(
                "BlueZ returned an invalid negotiated MTU", safe_to_log=True
            )
        return min(mtu - 3, 512)

    def _on_disconnected(self, session: object, client: BleakClient) -> None:
        # Protocol detachment stops notifications immediately; the same backend
        # may confirm physical release later, even after disconnect raised.
        if client is self._closing_client:
            self._closing_client = None
        if session is not self._session or client is not self._client:
            return
        self._detach(session)
        if self._disconnected_callback is not None:
            self._disconnected_callback(self)

    def _detach(self, session: object | None) -> None:
        if self._session is not session:
            return
        self._session = None
        self._client = None
        self._acquired_write_capacity = None
        self._reset_fragments()
        if self._pending is not None and not self._pending.done():
            self._pending.set_exception(
                MczBleConnectionError("BLE stove disconnected during request")
            )

    async def _close_client(self, client: BleakClient) -> None:
        try:
            # Failed subscription setup owns a connection, not a notify session.
            # Disconnect still releases any partially established subscription.
            if client.is_connected and self._notifying_client is client:
                try:
                    async with asyncio.timeout(_DISCONNECT_TIMEOUT):
                        await client.stop_notify(_CHAR_NOTIFY)
                except (BleakError, TimeoutError) as error:
                    _LOGGER.debug(
                        "BLE unsubscribe failed; disconnecting (%s; reason=%s)",
                        type(error).__name__,
                        ble_failure_reason(error) or "unavailable",
                    )
        finally:
            if self._notifying_client is client:
                self._notifying_client = None
            try:
                async with asyncio.timeout(_DISCONNECT_TIMEOUT):
                    await client.disconnect()
            except (BleakError, TimeoutError) as error:
                if self._closing_client is client and client.is_connected:
                    raise
                # The backend can settle its link in finally and still raise
                # because the remote disconnect request itself failed.
                _LOGGER.debug(
                    "BLE disconnect request failed after confirmed release "
                    "(%s; reason=%s)",
                    type(error).__name__,
                    ble_failure_reason(error) or "unavailable",
                )

    async def _cleanup(self, client: BleakClient) -> None:
        task = self._cleanup_task
        if task is None:
            if self._closing_client is not None and self._closing_client is not client:
                raise MczBleConnectionError("Previous BLE cleanup must complete first")
            self._closing_client = client
            task = self._cleanup_task = asyncio.create_task(self._close_client(client))
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            # Finish bounded resource cleanup before propagating caller cancellation.
            await asyncio.shield(task)
            raise
        finally:
            if self._cleanup_task is task and task.done():
                self._cleanup_task = None
                if not task.cancelled() and task.exception() is None:
                    self._closing_client = None

    async def _close_after_failure(
        self, client: BleakClient | None, session: object | None
    ) -> None:
        self._detach(session)
        if client is not None:
            try:
                await self._cleanup(client)
            except (BleakError, TimeoutError) as error:
                _LOGGER.warning(
                    "BLE cleanup failed after unsuccessful exchange or connection "
                    "(%s; reason=%s)",
                    type(error).__name__,
                    ble_failure_reason(error) or "unavailable",
                )

    async def disconnect(self) -> None:
        """Cancel opening/in-flight work and wait for bounded GATT cleanup."""
        if (opening := self._connect_task) is not None:
            opening.cancel()
            try:
                await asyncio.shield(opening)
            except asyncio.CancelledError:
                current = asyncio.current_task()
                if current is not None and current.cancelling():
                    raise
        client = self._client or self._closing_client
        self._detach(self._session)
        if client is not None:
            await self._cleanup(client)
        elif self._cleanup_task is not None:
            await asyncio.shield(self._cleanup_task)

    @property
    def owns_connection(self) -> bool:
        """Retain admission until opening/cleanup is joined or backend release is confirmed.

        A detached protocol session is not evidence of physical release. The
        retained backend's own state or matching callback supplies that evidence.
        """
        return (
            self._client is not None
            or self._closing_client is not None
            and self._closing_client.is_connected
            or self._connect_task is not None
            or self._cleanup_task is not None
        )

    @property
    def is_connected(self) -> bool:
        """Require subscription and completed setup for an exchange-ready session."""
        client = self._client
        return (
            client is not None
            and self._connect_task is None
            and self._notifying_client is client
            and client.is_connected
        )
