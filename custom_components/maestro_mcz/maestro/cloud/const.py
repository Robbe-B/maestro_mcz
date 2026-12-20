"""Constants for the maestro MCZ Integration."""

MCZ_BASE_URL = "https://s.maestro.mcz.it"
LOGIN_URL = f"{MCZ_BASE_URL}/hlapi/v1.0/Authorization/Login"
STOVE_INFO_URL = f"{MCZ_BASE_URL}/hlapi/v1.0/Nav/FirstVisibleObjectsPaginated"
STOVE_MODEL_URL = f"{MCZ_BASE_URL}/hlapi/v1.0/Model"
PING_URL = f"{MCZ_BASE_URL}/mcz/v1.0/Program/Ping"
APPLIANCE_URL = f"{MCZ_BASE_URL}/mcz/v1.0/Appliance"
ACTIVATE_PROGRAM_URL = f"{MCZ_BASE_URL}/mcz/v1.0/Program/ActivateProgram"
CONSUMPTION_URL = f"{MCZ_BASE_URL}/mcz/v1.0/Stats/Consumption"
TENTANT_ID = "7c201fd8-42bd-4333-914d-0f5822070757"
CONTENT_TYPE = "application/json"
CURRENT_FIRMWARE_URL = f"{MCZ_BASE_URL}/hlapi/v1.0/Firmware/Current"
LATEST_FIRMWARE_URL = f"{MCZ_BASE_URL}/mcz/v1.0/Firmware/Last"
FIRMWARE_DETAIL_URL = f"{MCZ_BASE_URL}/hlapi/v1.0/Firmware"
FIRMWARE_LABELS_URL = (
    f"{MCZ_BASE_URL}/hlapi/v1.0/Translations/Collection/M2.AppConsumer"
)
FIRMWARE_LANGUAGES = {
    "en": "en-us",
    "it": "it-it",
    "fr": "fr-fr",
    "de": "de-de",
    "es": "es-es",
    "da": "da-dk",
    "nl": "nl-nl",
    "pl": "pl-pl",
    "pt": "pt-pt",
}
