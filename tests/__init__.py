"""Test helpers for SMA Modbus."""

from homeassistant.config_entries import SOURCE_USER, ConfigEntry
from modbus_connection.mock import MockModbusConnection

from custom_components.sma_modbus.const import DOMAIN
from custom_components.sma_modbus.sma_modbus import DEVICE_CLASSES, DeviceType, Vendor
from custom_components.sma_modbus.sma_modbus.testing import set_input_registers


def make_entry(*, unique_id: str, data: dict) -> ConfigEntry:
    """Build an entry for registration with Home Assistant."""
    return ConfigEntry(
        domain=DOMAIN,
        version=1,
        minor_version=1,
        source=SOURCE_USER,
        title="SMA",
        unique_id=unique_id,
        data=data,
        discovery_keys={},
        options=None,
        subentries_data=None,
    )


SERIAL = 30001234
UNIQUE_ID = f"SMA{SERIAL}"


IDENTITIES = {
    DeviceType.SUNNY_HOME_MANAGER: (8128, 9343),
    DeviceType.SUNNY_BOY_SMART_ENERGY: (8009, 19128),
    DeviceType.SUNNY_BOY: (8001, 9401),
    DeviceType.SUNNY_TRIPOWER: (8001, 9344),
}


def preloaded_connection(device_type: DeviceType) -> MockModbusConnection:
    """Return a mock connection preloaded with measurement data."""
    connection = MockModbusConnection()
    device_cls = DEVICE_CLASSES[device_type]
    device = device_cls(connection)
    set_input_registers(
        connection,
        device,
        {
            "serial_number": SERIAL,
            "device_class": IDENTITIES[device_type][0],
            "device_type": IDENTITIES[device_type][1],
            "vendor": Vendor.SMA.value,
        },
    )
    return connection
