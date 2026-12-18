"""Test the SMA Modbus custom integration setup and sensor creation."""

from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PORT, EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_registry import async_entries_for_config_entry
from homeassistant.helpers.entity_registry import async_get as async_get_entity_registry
from modbus_connection import ModbusError
from modbus_connection.mock import MockModbusConnection

from custom_components.sma_modbus import DEVICE_CLASSES
from custom_components.sma_modbus.const import CONF_DEVICE_TYPE
from custom_components.sma_modbus.coordinator import SmaCoordinator
from custom_components.sma_modbus.sensor import SENSOR_DESCRIPTIONS
from custom_components.sma_modbus.sma_modbus import (
    DeviceType,
    UnsupportedDeviceError,
    Vendor,
    discover,
)
from custom_components.sma_modbus.sma_modbus.testing import set_input_registers

from . import make_entry

SERIAL = 30001234
UNIQUE_ID = f"SMA{SERIAL}"


IDENTITIES = {
    DeviceType.SUNNY_HOME_MANAGER: (8128, 9343),
    DeviceType.SUNNY_BOY_SMART_ENERGY: (8009, 19128),
    DeviceType.SUNNY_BOY: (8001, 9401),
    DeviceType.SUNNY_TRIPOWER: (8001, 9344),
}


def _preloaded_connection(device_type: DeviceType) -> MockModbusConnection:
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


@pytest.mark.parametrize(
    "device_type",
    [
        DeviceType.SUNNY_HOME_MANAGER,
        DeviceType.SUNNY_BOY_SMART_ENERGY,
        DeviceType.SUNNY_BOY,
        DeviceType.SUNNY_TRIPOWER,
    ],
)
async def test_setup_and_sensors(
    hass: HomeAssistant,
    device_type: DeviceType,
) -> None:
    """Test the integration sets up and exposes the device sensors."""
    connection = _preloaded_connection(device_type)

    entry = make_entry(
        unique_id=UNIQUE_ID,
        data={
            CONF_HOST: "192.168.178.1",
            CONF_PORT: 502,
            CONF_DEVICE_TYPE: device_type.value,
        },
    )

    with patch(
        "custom_components.sma_modbus.ModbusConnection", return_value=connection
    ):
        await hass.config_entries.async_add(entry)
        await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED

    coordinator: SmaCoordinator = entry.runtime_data
    assert coordinator.device_type is device_type

    entity_registry = async_get_entity_registry(hass)
    entities = async_entries_for_config_entry(entity_registry, entry.entry_id)
    assert len(entities) == len(SENSOR_DESCRIPTIONS[device_type])


async def test_setup_unload(
    hass: HomeAssistant,
) -> None:
    """Test the integration unloads cleanly."""
    device_type = DeviceType.SUNNY_BOY_SMART_ENERGY
    connection = _preloaded_connection(device_type)

    entry = make_entry(
        unique_id=UNIQUE_ID,
        data={
            CONF_HOST: "192.168.178.1",
            CONF_PORT: 502,
            CONF_DEVICE_TYPE: device_type.value,
        },
    )

    with patch(
        "custom_components.sma_modbus.ModbusConnection", return_value=connection
    ):
        await hass.config_entries.async_add(entry)
        await hass.async_block_till_done()

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_coordinator_update_failure(
    hass: HomeAssistant,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test the coordinator logs when the device becomes unavailable."""
    device_type = DeviceType.SUNNY_BOY_SMART_ENERGY
    connection = _preloaded_connection(device_type)

    entry = make_entry(
        unique_id=UNIQUE_ID,
        data={
            CONF_HOST: "192.168.178.1",
            CONF_PORT: 502,
            CONF_DEVICE_TYPE: device_type.value,
        },
    )

    with patch(
        "custom_components.sma_modbus.ModbusConnection", return_value=connection
    ):
        await hass.config_entries.async_add(entry)
        await hass.async_block_till_done()

    coordinator: SmaCoordinator = entry.runtime_data
    assert coordinator._was_available is True

    # Simulate a device failure.
    with patch.object(
        coordinator.device,
        "async_update",
        AsyncMock(side_effect=ModbusError("connection lost")),
    ):
        await coordinator.async_refresh()
        await hass.async_block_till_done()

    assert "became unavailable" in caplog.text
    assert coordinator._was_available is False

    # Simulate recovery.
    caplog.set_level("INFO")
    with patch.object(
        coordinator.device,
        "async_update",
        AsyncMock(),
    ):
        await coordinator.async_refresh()
        await hass.async_block_till_done()

    assert "is now available" in caplog.text
    assert coordinator._was_available is True


@pytest.mark.parametrize(
    ("vendor", "device_class", "model"),
    [
        (123, 8001, 9401),
        (461, 8001, 9999),
        (461, 8128, 9401),
        (461, 8009, 9401),
        (461, 8001, 19128),
    ],
)
async def test_reject_unsupported_labels(vendor, device_class, model):
    """Unknown model, mismatched class and non-SMA vendor must all fail closed."""
    c = MockModbusConnection()
    c.for_unit(3).input[30051] = [0, device_class, 0, model, 0, vendor, 0, 1234]
    with pytest.raises(UnsupportedDeviceError):
        await discover(c)


@pytest.mark.parametrize(
    ("serial", "family", "model"),
    [
        (SERIAL + 1, DeviceType.SUNNY_BOY_SMART_ENERGY, 19128),
        (SERIAL, DeviceType.SUNNY_BOY, 19128),
        (SERIAL, DeviceType.SUNNY_BOY_SMART_ENERGY, 19085),
    ],
)
async def test_setup_rejects_mismatch(hass, serial, family, model):
    """Never forward entities for another device."""
    entry = make_entry(
        unique_id=f"SMA{serial}",
        data={
            CONF_HOST: "192.0.2.1",
            CONF_DEVICE_TYPE: family.value,
            "device_model": model,
        },
    )
    connection = _preloaded_connection(DeviceType.SUNNY_BOY_SMART_ENERGY)
    with patch(
        "custom_components.sma_modbus.ModbusConnection", return_value=connection
    ):
        await hass.config_entries.async_add(entry)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert not hass.states.async_all("sensor")


async def test_device_replaced_while_polling(hass):
    """A changed identity after reconnect must make the sensors unavailable."""
    family = DeviceType.SUNNY_BOY_SMART_ENERGY
    entry = make_entry(
        unique_id=UNIQUE_ID,
        data={
            CONF_HOST: "192.0.2.1",
            CONF_DEVICE_TYPE: family.value,
        },
    )
    connection = _preloaded_connection(family)
    with patch(
        "custom_components.sma_modbus.ModbusConnection", return_value=connection
    ):
        await hass.config_entries.async_add(entry)
        await hass.async_block_till_done()
    coordinator = entry.runtime_data
    set_input_registers(connection, coordinator.device, {"serial_number": SERIAL + 1})
    await coordinator.async_refresh()
    assert not coordinator.last_update_success
    assert hass.states.async_all("sensor")
    assert all(
        state.state == "unavailable" for state in hass.states.async_all("sensor")
    )
    set_input_registers(connection, coordinator.device, {"serial_number": SERIAL})
    await coordinator.async_refresh()
    assert coordinator.last_update_success


async def test_mismatched_measurement_unit():
    """Never adopt an address based on a gateway label alone."""
    connection = _preloaded_connection(DeviceType.SUNNY_BOY_SMART_ENERGY)
    connection.for_unit(1).input[30051] = [0, 8009, 0, 19128, 0, 461, 0, 1234]
    with pytest.raises(UnsupportedDeviceError, match="disagree"):
        await discover(connection)


@pytest.mark.parametrize("error", [ModbusError("offline"), OSError("network down")])
async def test_retry_discovery(hass, error):
    """Retry a transient discovery failure and close both connections."""
    family = DeviceType.SUNNY_BOY_SMART_ENERGY
    entry = make_entry(
        unique_id=UNIQUE_ID,
        data={
            CONF_HOST: "192.0.2.1",
            CONF_DEVICE_TYPE: family.value,
        },
    )
    offline = MockModbusConnection()
    for uid in (1, 3):
        offline.for_unit(uid).fail_requests(error)
    online = _preloaded_connection(family)
    with patch(
        "custom_components.sma_modbus.ModbusConnection", side_effect=[offline, online]
    ):
        await hass.config_entries.async_add(entry)
        await hass.async_block_till_done()
        assert entry.state is ConfigEntryState.SETUP_RETRY
        assert not offline.connected
        assert not hass.states.async_all("sensor")
        hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert entry.state is ConfigEntryState.LOADED
        assert online.connected
        assert hass.states.async_all("sensor")
        assert await hass.config_entries.async_unload(entry.entry_id)
        assert not online.connected
