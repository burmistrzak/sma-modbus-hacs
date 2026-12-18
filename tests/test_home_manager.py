"""Read-only Sunny Home Manager discovery and access checks."""

from unittest.mock import patch

import pytest
from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.data_entry_flow import FlowResultType
from modbus_connection import IllegalDataAddressError, IllegalFunctionError

from custom_components.sma_modbus.config_flow import _async_discover
from custom_components.sma_modbus.const import CONF_UNIT_ID, DOMAIN
from custom_components.sma_modbus.sma_modbus import (
    DeviceType,
    SunnyHomeManager,
    UnsupportedDeviceError,
    discover,
)
from custom_components.sma_modbus.sma_modbus.home_manager import (
    HomeManagerDataUnavailable,
)
from custom_components.sma_modbus.sma_modbus.testing import set_input_registers

from . import preloaded_connection

SHM = DeviceType.SUNNY_HOME_MANAGER


@pytest.mark.parametrize("unit_id", [None, 1, 2])
async def test_home_manager_read_only(unit_id):
    connection = preloaded_connection(SHM)
    writes = []
    for uid in (1, 2):
        connection.for_unit(uid).on_write(writes.append)
    with patch(
        "custom_components.sma_modbus.config_flow.ModbusConnection",
        return_value=connection,
    ):
        info = await _async_discover("192.0.2.1", 502, unit_id)
    assert info.device_type is SHM
    assert info.unit_id == 2
    assert not writes
    assert not connection.connected
    assert all(event.address < 30201 for event in connection.for_unit(1).read_events)
    assert {event.address for event in connection.for_unit(2).read_events} == {
        30581,
        30865,
    }


@pytest.mark.parametrize(
    "error", [IllegalDataAddressError(), IllegalFunctionError(), None]
)
async def test_no_meter_data_error(hass, error):
    """A label alone is insufficient. Missing values differ from zero import."""
    connection = preloaded_connection(SHM)
    if error is not None:
        connection.for_unit(2).fail_requests(error)
    else:
        meter = SunnyHomeManager(connection)
        set_input_registers(connection, meter, dict.fromkeys(meter.meter_fields))
    r = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    with patch(
        "custom_components.sma_modbus.config_flow.ModbusConnection",
        return_value=connection,
    ):
        result = await hass.config_entries.flow.async_configure(
            r["flow_id"], {CONF_HOST: "192.0.2.1", CONF_PORT: 502, CONF_UNIT_ID: 0}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "no_meter_data"}
    assert not connection.connected
    assert not hass.config_entries.async_entries(DOMAIN)


async def test_access_recovers_without_writing():
    connection = preloaded_connection(SHM)
    meter = SunnyHomeManager(connection)
    meter.select_measurements(meter.meter_fields)
    unit = connection.for_unit(2)
    unit.fail_requests(IllegalDataAddressError())
    with pytest.raises(HomeManagerDataUnavailable):
        await meter.async_update()
    unit.fail_requests(None)
    unit.fail_read(30581, IllegalDataAddressError(), register_type="input")
    await meter.async_update()
    assert meter.grid_import_energy is None
    assert meter.grid_export_energy == 0
    assert meter.grid_import_power == 0


async def test_reserved_unit_rejects_inverter():
    connection = preloaded_connection(DeviceType.SUNNY_BOY)
    connection.for_unit(1).input.update(connection.for_unit(3).input)
    with pytest.raises(UnsupportedDeviceError, match="reserved"):
        await discover(connection, unit_id=2)
