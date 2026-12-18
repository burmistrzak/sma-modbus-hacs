"""The SMA Modbus custom integration.

This custom component bundles the ``sma_modbus`` device library (under
``sma_modbus/``) and opens its own Modbus TCP connection, so it can be tested
via HACS before the shared-connection Modbus integration lands in Home
Assistant core. Once it has, the core ``sma`` integration supersedes this one
and shares the connection instead of opening its own.
"""

import logging
from typing import Final

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryError, ConfigEntryNotReady
from modbus_connection import ModbusError, ModbusTcpParams
from modbus_connection.tmodbus import ModbusConnection

from .const import CONF_DEVICE_MODEL, CONF_DEVICE_TYPE, CONF_UNIT_ID, DEFAULT_PORT
from .coordinator import SmaCoordinator
from .sensor import enabled_measurements
from .sma_modbus import (
    DEVICE_CLASSES,
    DiscoveryInfo,
    UnsupportedDeviceError,
    Vendor,
    discover,
)

_LOGGER: Final = logging.getLogger(__name__)

PLATFORMS: Final = [Platform.SENSOR]

type SmaConfigEntry = ConfigEntry[SmaCoordinator]


def matches_entry(entry: ConfigEntry, info: DiscoveryInfo) -> bool:
    """Match the stored identity, allowing older entries without a model ID."""
    return (
        info.vendor == Vendor.SMA
        and entry.unique_id == f"SMA{info.serial_number}"
        and entry.data.get(CONF_DEVICE_TYPE) == info.device_type.value
        and entry.data.get(CONF_DEVICE_MODEL, info.device_model) == info.device_model
    )


async def async_setup_entry(hass: HomeAssistant, entry: SmaConfigEntry) -> bool:
    """Set up SMA from a config entry.

    A Modbus TCP connection is owned by this entry and closed when it unloads.
    """
    host: str = entry.data[CONF_HOST]
    port: int = entry.data.get(CONF_PORT, DEFAULT_PORT)
    unit_id: int | None = entry.data.get(CONF_UNIT_ID)

    connection = ModbusConnection(ModbusTcpParams(host=host, port=port))
    entry.async_on_unload(connection.close)

    # Discover the unit ID from the Type Label.  When a unit ID was stored
    # in the config entry, discovery reads from that unit directly.
    try:
        info = await discover(connection, unit_id=unit_id)
    except UnsupportedDeviceError as err:
        raise ConfigEntryError(str(err)) from err
    except (ModbusError, OSError) as err:
        raise ConfigEntryNotReady(f"Cannot read SMA device identity: {err}") from err
    if not matches_entry(entry, info):
        raise ConfigEntryError("SMA device identity differs from the configured device")
    device = DEVICE_CLASSES[info.device_type](connection, info.unit_id)

    device.select_measurements(enabled_measurements(hass, entry, info.device_type))

    coordinator = SmaCoordinator(hass, entry, device, info)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SmaConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
