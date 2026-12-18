"""Test the SMA Modbus config flow."""

from dataclasses import replace
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.sma_modbus.const import (
    CONF_DEVICE_MODEL,
    CONF_DEVICE_TYPE,
    CONF_UNIT_ID,
    DOMAIN,
)
from custom_components.sma_modbus.sma_modbus import (
    DeviceType,
    DiscoveryInfo,
    UnsupportedDeviceError,
    Vendor,
)

from . import make_entry

SERIAL = 30001234
UNIQUE_ID = f"SMA{SERIAL}"


@pytest.fixture(autouse=True)
def mock_setup():
    """Only exercise the config flow here. Never open a Modbus connection."""
    with (
        patch("custom_components.sma_modbus.async_setup_entry", return_value=True),
        patch("custom_components.sma_modbus.async_unload_entry", return_value=True),
    ):
        yield


def _mock_discovery_info(
    device_type: DeviceType = DeviceType.SUNNY_BOY_SMART_ENERGY,
) -> DiscoveryInfo:
    """Return a fake DiscoveryInfo."""
    return DiscoveryInfo(
        device_type=device_type,
        serial_number=SERIAL,
        unit_id=3,
        susy_id=270,
        modbus_profile_revision=1140,
        device_class=8009,
        device_model=19085,
        vendor=Vendor.SMA.value,
    )


async def test_user_flow_success(hass: HomeAssistant) -> None:
    """Test the user-initiated config flow succeeds."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    with patch(
        "custom_components.sma_modbus.config_flow._async_discover",
        AsyncMock(return_value=_mock_discovery_info()),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_HOST: "192.168.178.1", CONF_PORT: 502, CONF_UNIT_ID: 0},
        )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_DEVICE_MODEL] == 19085
    assert result["title"] == "192.168.178.1"
    assert result["data"][CONF_HOST] == "192.168.178.1"
    assert result["data"][CONF_PORT] == 502
    assert result["data"][CONF_DEVICE_TYPE] == DeviceType.SUNNY_BOY_SMART_ENERGY.value


async def test_user_flow_cannot_connect(hass: HomeAssistant) -> None:
    """Test the user flow shows an error when discovery fails."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )

    with patch(
        "custom_components.sma_modbus.config_flow._async_discover",
        AsyncMock(return_value=None),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_HOST: "192.168.178.1", CONF_PORT: 502, CONF_UNIT_ID: 0},
        )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"]["base"] == "cannot_connect"


async def test_user_flow_already_configured(hass: HomeAssistant) -> None:
    """Test the user flow aborts when the device is already configured."""
    entry = make_entry(
        unique_id=UNIQUE_ID,
        data={
            CONF_HOST: "192.168.178.1",
            CONF_PORT: 502,
            CONF_DEVICE_TYPE: DeviceType.SUNNY_BOY_SMART_ENERGY.value,
        },
    )
    await hass.config_entries.async_add(entry)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )

    with patch(
        "custom_components.sma_modbus.config_flow._async_discover",
        AsyncMock(return_value=_mock_discovery_info()),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_HOST: "192.168.178.50", CONF_PORT: 502, CONF_UNIT_ID: 0},
        )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == "192.168.178.1"


async def test_zeroconf_flow_success(hass: HomeAssistant) -> None:
    """Test the zeroconf discovery flow succeeds."""
    zeroconf_info = type(
        "ZeroconfServiceInfo",
        (),
        {
            "host": "192.168.178.1",
            "hostname": f"SMA{SERIAL}.local",
            "port": 80,
        },
    )()

    with patch(
        "custom_components.sma_modbus.config_flow._async_discover",
        AsyncMock(return_value=_mock_discovery_info()),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_ZEROCONF},
            data=zeroconf_info,
        )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "discovery_confirm"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {},
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_DEVICE_MODEL] == 19085
    assert result["title"] == "192.168.178.1"
    assert result["data"][CONF_HOST] == "192.168.178.1"
    assert result["data"][CONF_DEVICE_TYPE] == DeviceType.SUNNY_BOY_SMART_ENERGY.value


@pytest.mark.parametrize(
    ("info", "expected_reason"),
    [
        (_mock_discovery_info(), "already_configured"),
        (None, "device_mismatch"),
        (replace(_mock_discovery_info(), serial_number=SERIAL + 1), "device_mismatch"),
        (replace(_mock_discovery_info(), device_model=19128), "device_mismatch"),
        (replace(_mock_discovery_info(), vendor=999), "device_mismatch"),
        (_mock_discovery_info(DeviceType.SUNNY_BOY), "device_mismatch"),
    ],
)
async def test_zeroconf_address_change(
    hass: HomeAssistant, info, expected_reason
) -> None:
    """Only update a verified device, using its configured port and unit."""
    entry = make_entry(
        unique_id=UNIQUE_ID,
        data={
            CONF_HOST: "192.0.2.1",
            CONF_PORT: 1502,
            CONF_DEVICE_TYPE: DeviceType.SUNNY_BOY_SMART_ENERGY.value,
            CONF_DEVICE_MODEL: 19085,
            CONF_UNIT_ID: 5,
        },
    )
    await hass.config_entries.async_add(entry)
    zeroconf_info = type(
        "ZeroconfServiceInfo",
        (),
        {"host": "192.0.2.2", "hostname": f"SMA{SERIAL}.local.", "port": 80},
    )()
    with patch(
        "custom_components.sma_modbus.config_flow._async_discover", return_value=info
    ) as probe:
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_ZEROCONF},
            data=zeroconf_info,
        )
        await hass.async_block_till_done()
    probe.assert_awaited_once_with("192.0.2.2", 1502, unit_id=5)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == expected_reason
    moved = expected_reason == "already_configured"
    assert entry.data[CONF_HOST] == ("192.0.2.2" if moved else "192.0.2.1")


async def test_zeroconf_no_serial_falls_through(hass: HomeAssistant) -> None:
    """Test the zeroconf flow falls through to manual setup without a serial."""
    zeroconf_info = type(
        "ZeroconfServiceInfo",
        (),
        {
            "host": "192.168.178.1",
            "hostname": "unknown.local",
            "port": 80,
        },
    )()

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_ZEROCONF},
        data=zeroconf_info,
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"


async def test_user_flow_with_unit_id(hass: HomeAssistant) -> None:
    """Test the user flow stores a non-default unit ID when provided."""
    info = _mock_discovery_info()
    info = DiscoveryInfo(
        device_type=info.device_type,
        serial_number=info.serial_number,
        unit_id=5,
        susy_id=info.susy_id,
        modbus_profile_revision=info.modbus_profile_revision,
        device_class=info.device_class,
        device_model=info.device_model,
        vendor=info.vendor,
    )

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )

    with patch(
        "custom_components.sma_modbus.config_flow._async_discover",
        AsyncMock(return_value=info),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_HOST: "192.168.178.1", CONF_PORT: 502, CONF_UNIT_ID: 5},
        )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_UNIT_ID] == 5


async def test_unsupported_device_message(hass):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    with patch(
        "custom_components.sma_modbus.config_flow.discover",
        side_effect=UnsupportedDeviceError("unsupported"),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: "192.0.2.1", CONF_PORT: 502}
        )
    assert result["errors"] == {"base": "unsupported_device"}
