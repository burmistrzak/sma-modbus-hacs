"""Read-plan and failure isolation tests with real HA entity state."""

from unittest.mock import patch

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, STATE_UNAVAILABLE
from homeassistant.helpers import entity_registry as er
from modbus_connection import IllegalDataAddressError, ModbusTimeoutError

from custom_components.sma_modbus.const import CONF_DEVICE_TYPE, DOMAIN
from custom_components.sma_modbus.sma_modbus import DeviceType
from custom_components.sma_modbus.sma_modbus.testing import set_input_registers

from . import UNIQUE_ID, make_entry, preloaded_connection

FAMILY = DeviceType.SUNNY_BOY_SMART_ENERGY


def _requested(unit, address):
    return any(
        event.address <= address < event.address + event.count
        for event in unit.read_events
    )


async def _setup(hass, connection):
    entry = make_entry(
        unique_id=UNIQUE_ID,
        data={CONF_HOST: "192.0.2.1", CONF_DEVICE_TYPE: FAMILY.value},
    )
    with patch(
        "custom_components.sma_modbus.ModbusConnection", return_value=connection
    ):
        await hass.config_entries.async_add(entry)
        await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    return entry.runtime_data


def _state(hass, key):
    entity_id = er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{UNIQUE_ID}-{key}"
    )
    return hass.states.get(entity_id).state


async def test_default_poll_is_read_only_and_skips_disabled_blocks(hass):
    connection = preloaded_connection(FAMILY)
    unit = connection.for_unit(3)
    writes = []
    for uid in (1, 3):
        connection.for_unit(uid).on_write(writes.append)
    unit.fail_read(34659, IllegalDataAddressError(), register_type="input")
    coordinator = await _setup(hass, connection)
    assert not _requested(unit, 34659)
    unit.read_events.clear()
    await coordinator.async_refresh()
    assert not _requested(unit, 34659)
    assert not _requested(unit, 30847)  # disabled between two enabled sensors
    assert _requested(unit, 30845) and _requested(unit, 30849)
    assert not _requested(unit, 33017)  # unused rated power
    assert all(e.register_type == "input" for e in unit.read_events)
    assert not writes


async def test_registry_overrides_apply_to_first_refresh(hass):
    registry = er.async_get(hass)
    registry.async_get_or_create("sensor", DOMAIN, f"{UNIQUE_ID}-bms_operating_status")
    registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{UNIQUE_ID}-grid_frequency",
        disabled_by=er.RegistryEntryDisabler.USER,
    )
    connection = preloaded_connection(FAMILY)
    unit = connection.for_unit(3)
    unit.fail_read(34659, IllegalDataAddressError(), register_type="input")
    coordinator = await _setup(hass, connection)
    assert _requested(unit, 34659)
    assert not _requested(unit, 30803)
    assert _state(hass, "bms_operating_status") == STATE_UNAVAILABLE
    assert _state(hass, "ac_power") == "0"
    unit.read_events.clear()
    await coordinator.async_refresh()
    assert coordinator.last_update_success
    assert not _requested(unit, 34659)


async def test_split_rejected_block_and_discard_stale_value(hass):
    connection = preloaded_connection(FAMILY)
    unit = connection.for_unit(3)
    coordinator = await _setup(hass, connection)
    set_input_registers(
        connection, coordinator.device, {"pv_power": 1234, "pv_energy_total": 42000}
    )
    await coordinator.async_refresh()
    assert _state(hass, "pv_power") == "1234"
    assert coordinator.device.pv_energy_total == 42000
    unit.fail_read(35471, IllegalDataAddressError(), register_type="input")
    await coordinator.async_refresh()
    assert coordinator.last_update_success
    assert coordinator.device.pv_energy_total is None
    assert coordinator.device.unsupported_fields == {"pv_energy_total"}
    assert _state(hass, "pv_energy_total") == STATE_UNAVAILABLE
    unit.read_events.clear()
    set_input_registers(connection, coordinator.device, {"pv_power": 456})
    await coordinator.async_refresh()
    assert not _requested(unit, 35471)
    assert _state(hass, "pv_power") == "456"


async def test_transport_failure_is_not_an_unsupported_register(hass):
    connection = preloaded_connection(FAMILY)
    unit = connection.for_unit(3)
    coordinator = await _setup(hass, connection)
    unit.fail_read(35471, ModbusTimeoutError(), register_type="input")
    await coordinator.async_refresh()
    assert not coordinator.last_update_success
    assert not coordinator.device.unsupported_fields
    unit.fail_read(35471, None, register_type="input")
    await coordinator.async_refresh()
    assert coordinator.last_update_success
    assert _state(hass, "pv_power") == "0"
    unit.fail_read(30057, IllegalDataAddressError(), register_type="input")
    await coordinator.async_refresh()
    assert not coordinator.last_update_success
    assert not coordinator.device.unsupported_fields


async def test_invalid_phase_data_is_unknown_not_zero(hass):
    connection = preloaded_connection(FAMILY)
    coordinator = await _setup(hass, connection)
    set_input_registers(
        connection,
        coordinator.device,
        {
            "ac_voltage_l1": None,
            "ac_voltage_l2": None,
            "ac_voltage_l3": 23100,
        },
    )
    await coordinator.async_refresh()
    assert _state(hass, "ac_voltage_l1") == "unknown"
    assert _state(hass, "ac_voltage_l2") == "unknown"
    assert float(_state(hass, "ac_voltage_l3")) == 231
    assert coordinator.last_update_success
