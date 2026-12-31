"""Preserve MCZ wire behavior while rejecting incomplete or mismatched exchanges."""

import asyncio
import struct

import pytest

from custom_components.maestro_mcz.maestro.ble.ble_client import (
    MczBleAuthError,
    MczBleClient,
    MczBleModbusError,
    MczBleProtocolError,
)


@pytest.fixture
def client():
    """Use the protocol code without creating any Bluetooth connection."""
    return MczBleClient()


@pytest.fixture
async def pending(client):
    """Give frame-only tests a single response slot associated with one session."""
    client._session = object()
    future = asyncio.get_running_loop().create_future()
    client._pending = future
    return future


def notify(client, data):
    """Deliver bytes on the currently selected session, not a stale subscription."""
    client._on_notify(client._session, None, bytearray(data))


def test_encrypted_wire_vectors_are_unchanged(client):
    """Keep the original encryption, byte order, token, CRC and counter sequence."""
    # 1. Fixed vectors cover a read and a write with consecutive counters.
    read_request = bytes.fromhex("010312340002")
    write_request = bytes.fromhex("01061234abcd")
    # 2. Encode a read followed by a write using the original starting counter.
    read_frame = client._build_frame(read_request)
    write_frame = client._build_frame(write_request)
    # 3. No new outbound fragmentation or envelope interpretation changed the wire bytes.
    assert (
        read_frame.hex()
        == "bf959888b7f0802f8ce36525d9d53ddfc662e2b9ff678ae377c0f40a5cf56ece"
    )
    assert (
        write_frame.hex()
        == "2a1bef35c10e87a570bfe025c6a36b65928597ec40d0c94a198660b58b6ffa7b"
    )
    assert client._parse_frame(read_frame) == read_request
    assert client._parse_frame(write_frame) == write_request


def test_counter_wraps_without_inventing_a_response_echo_requirement(client):
    """A long-lived client must not overflow, and firmware response counters stay uninterpreted."""
    # 1. The next local frame is at the four-byte counter limit.
    client._counter = 0xFFFFFFFF
    pdu = bytes.fromhex("0103021234")
    # 2. Build frames on either side of the wrap.
    last_frame = client._build_frame(pdu)
    wrapped_frame = client._build_frame(pdu)
    # 3. Both retain valid envelopes; parsing does not require the outgoing request counter.
    assert client._decrypt(last_frame)[:4] == b"\xff" * 4
    assert client._decrypt(wrapped_frame)[:4] == b"\x00" * 4
    assert client._parse_frame(last_frame) == pdu
    assert client._parse_frame(wrapped_frame) == pdu


@pytest.mark.parametrize("count", [1, 2, 24, 67, 125])
async def test_read_registers_checks_requested_count_and_big_endian_values(
    connected_ble_client, ble_gatt, ble_reply, count
):
    """Keep full-sized reads and big-endian register values, not just plausible reply lengths."""
    # 1. The connected stove returns the requested number of distinct words.
    client = connected_ble_client
    values = [0x1234 + index for index in range(count)]
    response = b"\x01\x03" + bytes([count * 2]) + struct.pack(f">{count}H", *values)
    ble_reply(client, response)
    # 2. Read through the real framing and notification path.
    result = await client.read_registers(0x1234, count)
    # 3. The sent address/count and all returned values are exact.
    assert result == values
    wire = ble_gatt.write_gatt_char.await_args.args[1]
    assert client._parse_frame(wire) == b"\x01\x03\x12\x34" + struct.pack(">H", count)
    assert ble_gatt.write_gatt_char.await_args.kwargs == {"response": False}
    ble_gatt.write_gatt_char.assert_awaited_once()


@pytest.mark.parametrize(
    "response",
    [
        b"",
        b"\x01",
        b"\x02\x03\x02\x00\x01",
        b"\x01\x06",
        b"\x01\x03",
        b"\x01\x03\x01\x01",
        b"\x01\x03\x02\x01",
        b"\x01\x03\x02\x00\x01\x02",
        b"\x01\x03\x04\x00\x01\x00\x02",
        b"\x01\x83",
        b"\x01\x83\x02\x00",
    ],
)
async def test_malformed_read_response_closes_session(
    connected_ble_client, ble_gatt, ble_reply, response
):
    """A truncated or mismatched read must not leave the session reusable by later requests."""
    # 1. One response has the wrong slave/function/count/length or exception shape.
    client = connected_ble_client
    ble_reply(client, response)
    # 2. Reject it as a typed protocol error, never an IndexError or a partial value.
    with pytest.raises(MczBleProtocolError):
        await client.read_registers(0, 1)
    # 3. The ambiguous session is closed and the exchange was not repeated.
    assert not client.is_connected
    ble_gatt.disconnect.assert_awaited_once()
    ble_gatt.write_gatt_char.assert_awaited_once()


@pytest.mark.parametrize("function", [3, 6])
@pytest.mark.parametrize("code", [1, 2, 3, 4])
async def test_well_formed_modbus_exceptions_preserve_their_code(
    connected_ble_client, ble_gatt, ble_reply, function, code
):
    """A definite device rejection preserves its reason without falsely confirming a write."""
    # 1. A valid exception answers this exact function.
    client = connected_ble_client
    ble_reply(client, bytes([1, function | 0x80, code]))
    # 2. Read and write operations surface the same typed protocol exception.
    operation = client.read_registers if function == 3 else client.write_register
    with pytest.raises(MczBleModbusError) as failure:
        await operation(0, 1)
    # 3. The definite response permits another explicitly requested exchange, but no retry.
    assert failure.value.function == function
    assert failure.value.exception_code == code
    assert client.is_connected
    ble_gatt.write_gatt_char.assert_awaited_once()


@pytest.mark.parametrize(
    ("register", "count"),
    [
        (-1, 1),
        (65536, 1),
        (0, 0),
        (0, 126),
        (65535, 2),
        (True, 1),
        (0, False),
        (0.0, 1),
        (0, 1.0),
        (None, 1),
        (0, "1"),
    ],
)
async def test_invalid_modbus_ranges_do_not_send_requests(
    connected_ble_client, ble_gatt, register, count
):
    """Invalid caller input cannot reach hardware or change the current connection."""
    # 1. A valid connection exists, but the requested range is invalid.
    # 2. Reject input before encoding or writing anything.
    with pytest.raises(ValueError, match="register range"):
        await connected_ble_client.read_registers(register, count)
    # 3. No exchange happened and the existing session is still usable.
    ble_gatt.write_gatt_char.assert_not_awaited()
    assert connected_ble_client.is_connected


@pytest.mark.parametrize("register", [0, 65535])
async def test_boundary_register_is_a_valid_single_read(
    connected_ble_client, ble_reply, register
):
    """The full unsigned register-address space remains accessible without range overflow."""
    # 1. The stove returns one word at the first or last valid address.
    ble_reply(connected_ble_client, b"\x01\x03\x02\xab\xcd")
    # 2. Read that exact boundary address.
    result = await connected_ble_client.read_registers(register, 1)
    # 3. No legitimate boundary value was rejected or truncated.
    assert result == [0xABCD]


@pytest.mark.parametrize(
    ("register", "value"),
    [
        (0, 0),
        (65535, 65535),
        (0x1234, 0xABCD),
        (1022, 0),
        (1022, 1),
        (2766, 0),
        (2766, 1),
        (1003, 1),
        (1003, 5),
        (1027, 550),
        (1040, 65),
        (1041, 23),
        (1789, 0),
        (1789, 61),
        (1790, 65535),
        (907, 1),
    ],
)
async def test_write_requires_exact_echo_and_sends_once(
    connected_ble_client, ble_gatt, ble_reply, register, value
):
    """Confirm a register write only when the device echoes the entire requested address and value."""
    # 1. The stove supplies the exact standard single-register write echo.
    client = connected_ble_client
    request = struct.pack(">BBHH", 1, 6, register, value)
    ble_reply(client, request)
    # 2. Perform one low-level write, not an HA entity command.
    await client.write_register(register, value)
    # 3. Every outbound field is preserved and the operation was sent once.
    ble_gatt.write_gatt_char.assert_awaited_once()
    sent_frame = ble_gatt.write_gatt_char.await_args.args[1]
    assert client._parse_frame(sent_frame) == request
    assert client.is_connected


@pytest.mark.parametrize(
    ("register", "value"),
    [
        (-1, 0),
        (65536, 0),
        (0, -1),
        (0, 65536),
        (True, 1),
        (1, False),
        (0.0, 1),
        (1, 1.0),
        (None, 1),
        (1, "1"),
    ],
)
async def test_invalid_write_inputs_never_reach_hardware(
    connected_ble_client, ble_gatt, register, value
):
    """Reject bools, coercible values and overflow rather than writing a different register value."""
    # 1. The caller supplies an invalid unsigned address or value.
    # 2. Validate before framing and before GATT submission.
    with pytest.raises(ValueError, match="address or value"):
        await connected_ble_client.write_register(register, value)
    # 3. An invalid command did not cause an exchange or disturb the session.
    ble_gatt.write_gatt_char.assert_not_awaited()
    assert connected_ble_client.is_connected


@pytest.mark.parametrize(
    "response",
    [
        b"",
        b"\x01",
        bytes.fromhex("02061234abcd"),
        bytes.fromhex("01031234abcd"),
        bytes.fromhex("01061235abcd"),
        bytes.fromhex("01061234abce"),
        bytes.fromhex("01061234ab"),
        bytes.fromhex("01061234abcd00"),
        b"\x01\x86",
        b"\x01\x86\x02\x00",
        b"\x01\x83\x02",
    ],
)
async def test_malformed_write_echo_fails_without_repeating_the_write(
    connected_ble_client, ble_gatt, ble_reply, response
):
    """An uncertain write result closes its session instead of treating any reply as success."""
    # 1. A reply is present, but it does not confirm the requested single-register write.
    client = connected_ble_client
    ble_reply(client, response)
    # 2. Surface the exact-protocol failure.
    with pytest.raises(MczBleProtocolError):
        await client.write_register(0x1234, 0xABCD)
    # 3. Never automatically repeat a potentially executed write.
    assert not client.is_connected
    ble_gatt.write_gatt_char.assert_awaited_once()
    ble_gatt.disconnect.assert_awaited_once()


@pytest.mark.parametrize("size", [12, 16, 20, 31, 48])
@pytest.mark.parametrize(
    "address,count,offset",
    [(800, 67, 6), (700, 30, 9), (1000, 48, 22), (1789, 2, 1), (900, 11, 3)],
)
async def test_measurement_block_read_accepts_fragmented_notifications(
    connected_ble_client, ble_gatt, size, address, count, offset
):
    """Every named measurement block must survive encrypted fragments without losing words."""
    # 1. The response contains distinct synthetic words, including signed temperature.
    client = connected_ble_client
    words = list(range(count))
    words[offset] = 0xFFE0
    response = b"\x01\x03" + bytes([count * 2]) + struct.pack(f">{count}H", *words)

    async def reply(*args, **kwargs):
        frame = client._build_frame(response)
        parts = [frame[index : index + size] for index in range(0, len(frame), size)]
        callback = ble_gatt.start_notify.await_args.args[1]
        for index, part in enumerate(parts, 1):
            callback(None, bytearray(b"##" + bytes([len(parts), index]) + part))

    ble_gatt.write_gatt_char.side_effect = reply
    # 2. Exercise the actual request, encrypted response and notification assembler.
    result = await client.read_registers(address, count)

    # 3. One request returns every word without retries or speculative limit changes.
    assert result == words
    wire = ble_gatt.write_gatt_char.await_args.args[1]
    assert client._parse_frame(wire) == b"\x01\x03" + struct.pack(">HH", address, count)
    ble_gatt.write_gatt_char.assert_awaited_once()
    assert client.is_connected


async def test_calendar_write_is_one_exact_contiguous_request(
    connected_ble_client, ble_gatt, ble_reply
):
    """Commit the calendar and strobe together, without touching neighboring commands."""
    # 1. One response acknowledges only start address and count, not the written data.
    client = connected_ble_client
    ble_reply(client, bytes.fromhex("011003840005"))
    # 2. Submit the five packed clock words through real encryption and notification handling.
    await client.write_registers(900, (0x0C1F, 2026, 0x3B17, 0x033A, 0x0101))
    # 3. The exact function-16 payload stops at 904 and is sent only once.
    frame = ble_gatt.write_gatt_char.await_args.args[1]
    assert client._parse_frame(frame) == bytes.fromhex(
        "0110038400050a0c1f07ea3b17033a0101"
    )
    assert len(frame) == 48
    ble_gatt.write_gatt_char.assert_awaited_once()
    assert client.is_connected


@pytest.mark.parametrize(
    "response",
    ["011003850005", "011003840004", "01100384000500", "01100384", "010603840005"],
)
async def test_contiguous_write_rejects_uncertain_acknowledgments(
    connected_ble_client, ble_gatt, ble_reply, response
):
    """A wrong address/count or malformed acknowledgment must close the session without replay."""
    # 1. A response fails to acknowledge precisely the requested calendar span.
    client = connected_ble_client
    ble_reply(client, bytes.fromhex(response))
    # 2. Run the same command path as the calendar.
    with pytest.raises(MczBleProtocolError):
        await client.write_registers(900, (1, 2, 3, 4, 5))
    # 3. No second write can silently duplicate an uncertain commit.
    assert not client.is_connected
    ble_gatt.disconnect.assert_awaited_once()
    ble_gatt.write_gatt_char.assert_awaited_once()


@pytest.mark.parametrize(
    "address,values",
    [
        (-1, (0,)),
        (65535, (0, 0)),
        (True, (0,)),
        (900, ()),
        (900, (0,) * 124),
        (900, (True,)),
        (900, (-1,)),
        (900, (65536,)),
        (900, (1.0,)),
    ],
)
async def test_contiguous_write_rejects_invalid_words_before_traffic(
    connected_ble_client, ble_gatt, address, values
):
    """Protocol validation must reject an unrepresentable command before GATT submission."""
    # 1. One address, count or word cannot be encoded as the declared protocol value.
    # 2. Submit it without arranging a reply, because there must be no traffic.
    with pytest.raises(ValueError):
        await connected_ble_client.write_registers(address, values)
    # 3. The existing session remains untouched.
    ble_gatt.write_gatt_char.assert_not_awaited()
    assert connected_ble_client.is_connected


async def test_contiguous_write_preserves_modbus_rejection(
    connected_ble_client, ble_gatt, ble_reply
):
    """A definite function-16 exception must surface its code without resubmitting the command."""
    # 1. The stove explicitly rejects the multiple-register function.
    ble_reply(connected_ble_client, bytes.fromhex("019002"))
    # 2. The caller receives the original rejection.
    with pytest.raises(MczBleModbusError) as failure:
        await connected_ble_client.write_registers(900, (1, 2, 3, 4, 5))
    # 3. The verified response is not mistaken for an uncertain timeout or retried.
    assert failure.value.function == 16
    assert failure.value.exception_code == 2
    assert connected_ble_client.is_connected
    ble_gatt.write_gatt_char.assert_awaited_once()


@pytest.mark.parametrize("size", [12, 16, 20, 31, 48])
async def test_fragmented_response_completes_only_after_last_piece(
    client, pending, size
):
    """Assemble numbered notifications even when fragments do not align with AES blocks."""
    # 1. One encrypted reply is split across correctly numbered notifications.
    pdu = b"\x01\x03\x04\x12\x34\xab\xcd"
    frame = client._build_frame(pdu)
    parts = [frame[index : index + size] for index in range(0, len(frame), size)]
    # 2. Process each fragment through the actual assembler.
    for index, part in enumerate(parts, 1):
        notify(client, b"##" + bytes([len(parts), index]) + part)
        assert pending.done() is (index == len(parts))
    # 3. The complete response is returned once and no fragments remain.
    assert await pending == pdu
    assert client._fragments == []
    assert client._fragment_count == 0


@pytest.mark.parametrize(
    "fragments",
    [
        [b"##"],
        [b"##\x01\x01"],
        [b"##\x00\x01x"],
        [b"##\x01\x00x"],
        [b"##\x01\x02x"],
        [b"##\x02\x02x"],
        [b"##\x02\x01x", b"##\x02\x01x"],
        [b"##\x02\x01x", b"##\x03\x02x"],
        [b"##\x03\x01x", b"##\x03\x03x"],
        [b"##\x02\x01x", b"unframed"],
        [b"##\x01\x01x"],
        [b"##\x02\x01" + b"x" * 200, b"##\x02\x02" + b"x" * 100],
        [b"x" * 289],
    ],
)
async def test_invalid_fragments_fail_the_pending_response(client, pending, fragments):
    """Malformed, interrupted or oversized fragments cannot be accepted as partial success."""
    # 1. One response has an invalid fragment sequence or frame size.
    # 2. Deliver every piece, including pieces arriving after the failure.
    for fragment in fragments:
        notify(client, fragment)
    with pytest.raises(MczBleProtocolError):
        await pending
    # 3. Later pieces did not accumulate or overwrite the error.
    assert client._fragments == []
    assert client._fragment_count == 0


async def test_maximum_response_and_unsolicited_notifications(client, pending):
    """Keep maximum-size reads bounded and ignore notifications without an outstanding request."""
    # 1. The largest Modbus read fits exactly within the known encrypted-frame bound.
    pdu = b"\x01\x03\xfa" + b"\x00" * 250
    frame = client._build_frame(pdu)
    assert len(frame) == 288
    # 2. Complete it through two fragments, then deliver an unsolicited partial response.
    notify(client, b"##\x02\x01" + frame[:144])
    notify(client, b"##\x02\x02" + frame[144:])
    assert await pending == pdu
    notify(client, b"##\x02\x01ignored")
    client._pending = None
    notify(client, b"##\x02\x01ignored")
    # 3. Completed or absent request slots do not retain arbitrary fragments.
    assert client._fragments == []


@pytest.mark.parametrize(
    "damage", ["padding-byte", "padding-zero", "padding-long", "crc", "token"]
)
async def test_corrupted_envelopes_fail_explicitly(client, pending, damage):
    """Preserve padding, CRC and token checks instead of returning plausible register bytes."""
    # 1. Change one authenticated-envelope component while keeping AES block alignment.
    plain = bytearray(client._decrypt(client._build_frame(b"\x01\x03\x02\x00\x01")))
    if damage == "padding-byte":
        plain[-2] ^= 1
    elif damage == "padding-zero":
        plain[-1] = 0
    elif damage == "padding-long":
        plain[-1] = 17
    elif damage == "crc":
        plain[20] ^= 1
    else:
        plain[4] ^= 1
    # 2. Deliver the corrupt envelope to the outstanding request.
    notify(client, client._encrypt(bytes(plain)))
    with pytest.raises(MczBleProtocolError) as failure:
        await pending
    # 3. Invalid reply content is not proof of rejected authentication.
    assert not isinstance(failure.value, MczBleAuthError)
    assert client._fragments == []


@pytest.mark.parametrize("operation", ["read", "write"])
async def test_invalid_response_token_closes_session_without_replaying_request(
    connected_ble_client, ble_gatt, ble_reply, ble_device, ble_connector, operation
):
    """A later invalid token must reject the reply without preventing a fresh session."""
    # 1. The session has already exchanged a valid response before the damaged reply.
    client = connected_ble_client
    ble_reply(client, b"\x01\x03\x02\x00\x01")
    assert await client.read_registers(0, 1) == [1]
    previous_session = client._session
    plain = bytearray(client._decrypt(client._build_frame(b"\x01\x03\x02\x00\x01")))
    plain[4] ^= 1
    invalid_frame = client._encrypt(bytes(plain))
    ble_gatt.write_gatt_char.reset_mock()

    async def invalid_reply(*args, **kwargs):
        notify(client, invalid_frame)

    ble_gatt.write_gatt_char.side_effect = invalid_reply
    # 2. One explicit read or write receives the invalid token.
    request = client.read_registers if operation == "read" else client.write_register
    with pytest.raises(MczBleProtocolError) as failure:
        await request(0, 1)
    assert not isinstance(failure.value, MczBleAuthError)
    assert not client.is_connected
    assert not client.owns_connection
    ble_gatt.disconnect.assert_awaited_once()
    ble_gatt.write_gatt_char.assert_awaited_once()

    # 3. Only an explicit new session can read again, without replaying the failed request.
    await client.connect(ble_device)
    assert client._session is not previous_session
    ble_reply(client, b"\x01\x03\x02\x00\x02")
    result = await client.read_registers(0, 1)
    assert result == [2]
    assert ble_connector.await_count == 2
    assert ble_gatt.write_gatt_char.await_count == 2


@pytest.mark.parametrize("ciphertext", [b"", b"x" * 16, b"x" * 31, b"x" * 33])
def test_invalid_encrypted_frame_lengths_are_rejected(client, ciphertext):
    """Malformed AES frame sizes are rejected before attempting to interpret device data."""
    # 1. The ciphertext is truncated or not block-aligned.
    # 2. Parse using the real frame validator.
    result = client._parse_frame(ciphertext)
    # 3. No partial PDU is returned.
    assert result is None


def test_missing_modbus_body_is_rejected(client):
    """A valid encrypted envelope with no Modbus body is not a successful response."""
    # 1. Encrypt an otherwise valid empty envelope.
    frame = client._build_frame(b"")
    # 2. Parse its contents.
    result = client._parse_frame(frame)
    # 3. A missing response cannot masquerade as an empty successful read.
    assert result is None
