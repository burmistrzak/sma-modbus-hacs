"""Test helpers for SMA Modbus."""

from homeassistant.config_entries import SOURCE_USER, ConfigEntry

from custom_components.sma_modbus.const import DOMAIN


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
