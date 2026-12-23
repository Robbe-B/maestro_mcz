"""Cached BLE measurements, separate from connection policy and Cloud replies."""

from dataclasses import dataclass
from datetime import datetime

from .binding_types import BleReadingBinding
from .controller.controller_interface import BleRegisterValues

STATUS_REGISTER = 800
STATUS_WORD_COUNT = 67
SERIAL_REGISTER = 0x0ADC
SERIAL_WORD_COUNT = 8


@dataclass(frozen=True)
class MeasurementBlock:
    """A named protocol acquisition block, independent of feature decoding."""

    name: str
    address: int
    word_count: int


# State registers, not the Cloud Status response. Raw labels below do not
# establish feature support, units or scaling; binding decoders are authoritative.
# 800: low byte phase, high byte subphase.
# 801: low byte sub-subphase, high byte IM07 limit index.
# 802: low byte stove category, high byte secondary state (interpretation unconfirmed).
#      Categories 0..6: power-on, off, standby, working, alarm, cold test, screw loading.
# 803: low byte alarm number, high byte actual power (not requested power).
# 804..805: low/high byte speed indices for fans 1/2 and 3/4.
# 806: installation ambient temperature; 807..809: ducted ambient probes 1..3.
# 810: pellet autonomy; 811: boiler temperature setting; 812: pump-stop temperature.
# 813: low byte maximum power, high byte brushless gearmotor unlock phase.
# 814: current mode (0 manual, 1 auto, 2 overnight, 3 comfort, 4 turbo).
# 815..817: power time, cycle time, data-bank count (time units unconfirmed).
# 818..819: 32-bit flags, low word first. Word 818 bit 5 is active Silent;
#           bit 6 is schedule enable.
#           Word 819 bits 5/8/10 label hot startup,
#           air cleaning in progress/cleaning in progress; other bits unconfirmed here.
# 820..821: lifetime ignition count; 822..831: lifetime work times 1..5,
#           consecutive two-word minute counters, low word first;
#           832..833: independent total work minutes. Bindings report whole hours.
# 834..843: service work times 1..5, same packing; 844..845: service total work time.
# 846..847: signed remaining service minutes, low word first; whole hours truncate
#           toward zero, preserving negative overdue hours; 848: device-presence flags.
# 849..851: reset cause, component-info CRC16, nonvolatile-memory CRC16.
# 852..854: cleaning duration, limitation duration, cleaning interval.
# 855: low byte CORE phase, high byte torque-reduction count.
# 856..860: active power-setting values 1..5.
# 861: low/high byte reduced-load counts for shutdown/active operation.
# 862: low byte display test-key flags, high byte pump-feedback frequency.
# 863: additional state flags; bit 3 labels over-firing shutdown.
# 864..866: pump feedback, standby-entry time, over-firing time.
# Unlisted flag bits and timing/scaling semantics remain unconfirmed. Only the
# ambient, mode, climate, current-state, alarm, lifetime-counter and maintenance bindings
# decode features from this block.
STATUS_BLOCK = MeasurementBlock("Status", STATUS_REGISTER, STATUS_WORD_COUNT)

# Live values mixes measurements, settings and equipment signals:
# 700..702: NTC temperature probes 1..3; 703: boiler/water; 704: buffer;
# 705: circuit board; 706: domestic hot-water tank; 707: external probe;
# 708: lower storage-tank probe; 709: exhaust thermocouple; 710: thermocouple
# temperature setting; 711: panel temperature.
# 712..714: air pressure (Pascal reading, pressure reading, setting);
# 715: water pressure; 716: water flow; 717: digital input flags, bit 7 is
# the hopper probe's enough-pellets input (the low warning inverts it).
# 718..720: auger requested speed, actual speed, output.
# 721..723: exhaust-fan requested speed, actual speed, output.
# 724..727: heat-exchanger fan values 1..4; 728: pump value; 729: digital output flags.
# Feature bindings decode supported water and 705/709 temperatures, the 717
# hopper input, 719/722 actual speeds and the 728 pump output.
# Other labels do not establish units,
# scaling, supported controls or equivalence to Cloud fields.
LIVE_VALUES_BLOCK = MeasurementBlock("Live values", 700, 30)
# Status exchange combines the calendar with independent command words:
# 900: low byte day, high byte month; 901: full year.
# 902: low byte hour (0..23), high byte minute.
# 903: low byte second, high byte weekday (Monday 0..Sunday 6).
# 904: low byte clock-format flag, high byte calendar-set flag.
# 905: sleep time; 906: on/off command; 907: alarm-reset command.
# 908..910: maintenance reset, forced shutdown, auger-loading command.
# No reserved fields. Acquisition grants no command support; the clock binding
# commits only 900..904 and never writes the remaining words.
STATUS_EXCHANGE_BLOCK = MeasurementBlock("Status exchange", 900, 11)
# Operational settings cover language, mode, power, temperature, fans, display
# and HYDRO configuration. These labels do not grant controls:
# 1000..1002: language, operating mode, temperature display unit.
# 1003..1007: manual power setting, silent enable, daylight-saving enable,
#            continuous auger mode, 12/24-hour display.
# 1008..1010: display brightness, standby delay, buzzer tones.
# 1011..1014: room negative/positive hysteresis, eco negative/positive hysteresis.
# 1015..1017: room temperature settings 1..3.
# 1018..1021: fan settings 1..4; 1022: eco Start / stop enable.
# 1023: pellet-level sensor enable, 0 disabled / 1 enabled; other codes unknown.
# 1024..1026: brazier cleaning, room input, display parallel mode.
# 1027..1030: pump-on minimum temperature, boiler negative/positive hysteresis,
#            boiler temperature setting.
# 1031..1034: storage-tank setting, negative/positive hysteresis, hot-water setting.
# 1035..1038: temperature inputs 2/3, flow input, summer/winter setting.
# 1039..1043: maximum HYDRO power, buffer negative/positive hysteresis,
#            buffer setting, installation configuration.
# 1044..1047: boiler/storage-tank differential, boiler/buffer differential,
#            auxiliary relay configuration, boiler consent-temperature threshold.
# Implemented controls use requested power, climate mode/targets, fans, eco enable,
# buzzer tones, room/eco and supported HYDRO hysteresis, and pump-on temperature.
# These temperature settings use signed tenths of a degree; tones use unscaled
# 0 silent, 1 normal, 2 high. Requested Silent is a command, not the observed
# active Silent flag in the Status block.
OPERATIONAL_SETTINGS_BLOCK = MeasurementBlock("Operational settings", 1000, 48)
# These adjacent parameters lie outside Operational settings. This integration-owned
# read supplies authoritative cached observations for both standby-delay controls.
# 1789: standby-exit (ignition) delay; 1790: standby-entry (shutdown) delay.
# Both are unscaled unsigned seconds; this two-word block has no reserved fields.
STANDBY_DELAYS_BLOCK = MeasurementBlock("Standby delays", 1789, 2)
# The heating-water target's independent maximum-flow cap is a signed-tenths
# parameter. Acquire only this word when a heating-water control is declared.
HEATING_WATER_LIMIT_BLOCK = MeasurementBlock("Heating-water limit", 1834, 1)
MEASUREMENT_BLOCKS = (
    STATUS_BLOCK,
    LIVE_VALUES_BLOCK,
    OPERATIONAL_SETTINGS_BLOCK,
    STANDBY_DELAYS_BLOCK,
    STATUS_EXCHANGE_BLOCK,
)

# Component information, acquired on verified connection and hourly while BLE is active:
# 108..115: motherboard name; 116..123: bootloader name; 124..131: bootloader version.
# 132..139: application name; 140..147: application version.
# 148: motherboard compatibility number; 149: reserved, no interpreted value.
# 150..157: connection-module serial (private; redact from diagnostic exports).
# 158..165: connection-module board name; 166..173: bootloader name;
# 174..181: bootloader version; 182..189: application name; 190..197: version.
# 198: connection-module compatibility number; 199: reserved, no interpreted value.
# Text spans contain low-byte-first character pairs, terminated by the first NUL.
# Motherboard serial 100..107 and panel firmware are outside this block.
COMPONENT_INFORMATION_BLOCK = MeasurementBlock("Component information", 108, 92)
# 1991..1998: active data-bank name, using the same text encoding.
DATABASE_INFORMATION_BLOCK = MeasurementBlock("Database information", 1991, 8)
INFORMATION_BLOCKS = (COMPONENT_INFORMATION_BLOCK, DATABASE_INFORMATION_BLOCK)
ALARM_HISTORY_HEADER = MeasurementBlock("Alarm-history header", 2026, 1)
ALARM_HISTORY_START = 2028
ALARM_HISTORY_RECORD_WORD_COUNT = 4
# Header low byte counts entries (saturating at 100); high byte is the next slot.
# Each record is a low-word-first timestamp, a full alarm-code word and a reserved word.
# Capture only the newest insertion, bracketed by matching header reads.


@dataclass(frozen=True)
class BleData:
    """Retained measurement blocks, not a claim of live availability.

    Updates retain the Status and Live values protocol blocks. Bindings
    decode only declared values; other words remain uninterpreted evidence.
    Each block keeps its own capture time. Identity exchanges are separate.
    """

    registers: tuple[BleRegisterValues, ...] = ()

    @property
    def captured_at(self) -> datetime | None:
        return max((block.captured_at for block in self.registers), default=None)

    def block_for(self, address: int, word_count: int = 1) -> BleRegisterValues | None:
        """Find actual captured words without inventing missing ranges."""
        return next(
            (
                block
                for block in self.registers
                if block.address <= address
                and address + word_count <= block.address + len(block.values)
            ),
            None,
        )

    def read[T](self, binding: BleReadingBinding[T]) -> T | None:
        """Decode from the containing block; missing words remain unknown."""
        address = self.address_for(binding)
        block = (
            self.block_for(address, binding.word_count) if address is not None else None
        )
        if block is None:
            return None
        assert address is not None
        offset = address - block.address
        return binding.decode(block.values[offset : offset + binding.word_count])

    def address_for[T](self, binding: BleReadingBinding[T]) -> int | None:
        """Resolve a binding-owned record offset without fabricating a contiguous capture."""
        if binding.offset_by is None:
            return binding.address
        offset = self.read(binding.offset_by)
        return binding.address + offset if offset is not None else None
