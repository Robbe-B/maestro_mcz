"""Constants for the maestro_mcz integration."""

from enum import StrEnum

DOMAIN = "maestro_mcz"
MANUFACTURER = "MCZ"
DEFAULT_POLLING_INTERVAL = 10
MOCKED_FOLDER = "MOCKED_FOLDER"
PREVIEW_BLE_PAIRING = "bluetooth_pairing"
CONF_BLE_ASSOCIATIONS = "ble_associations"
CONF_CONNECTION_PREFERENCE = "connection_preference"
CONF_STOVE_METADATA = "stove_metadata"


class BleConnectionPreference(StrEnum):
    """Per-stove live connection policy; Cloud-only preserves existing behavior."""

    CLOUD_ONLY = "cloud_only"
    CLOUD_WITH_BLE_FAILOVER = "cloud_with_ble_failover"
    BLE_WITH_CLOUD_FAILOVER = "ble_with_cloud_failover"
    BLE_ONLY = "ble_only"


# M1 board families keyed by their sensor-set identifiers.
M1_BOARD_TYPES = {
    (
        "7c201fd8-42bd-4333-914d-0f5822070757\u00a7"
        "00000000-0000-0000-0000-000000000000\u00a7"
        "314b03b8-f4ed-11eb-a33c-0242ac120003"
    ): "M1.Air",
    (
        "7c201fd8-42bd-4333-914d-0f5822070757\u00a7"
        "2132564a-aa41-46be-a31c-7e26f94692ce\u00a7"
        "8f90d262-2818-4054-b3ec-5f71f0e90466"
    ): "M1.Hydro",
}
