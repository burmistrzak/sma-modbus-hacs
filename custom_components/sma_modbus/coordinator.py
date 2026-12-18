"""DataUpdateCoordinator that polls an SMA device."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
)
from modbus_connection import ModbusError

from .const import DOMAIN, SCAN_INTERVAL
from .sma_modbus import DiscoveryInfo, SmaComponent

_LOGGER = logging.getLogger(__name__)

type SmaCoordinatorConfigEntry = ConfigEntry[SmaCoordinator]


class SmaCoordinator(DataUpdateCoordinator[SmaComponent]):
    """Poll an SMA device through its Modbus unit."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: SmaCoordinatorConfigEntry,
        device: SmaComponent,
        info: DiscoveryInfo,
    ) -> None:
        """Initialize the SMA coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            config_entry=entry,
            update_interval=SCAN_INTERVAL,
        )
        self.device = device
        self.device_type = info.device_type
        self._info = info
        self._was_available = False

    async def _async_update_data(self) -> SmaComponent:
        """Refresh all SMA data."""
        # Listener contexts reflect changes to enabled entities after setup.
        if active := set(self.async_contexts()):
            self.device.select_measurements(active)
        try:
            await self.device.async_update()
            if not self._info.matches(self.device):
                raise ModbusError("Measurement unit identity changed or is missing")
        except (ModbusError, OSError) as err:
            if self._was_available:
                _LOGGER.warning(
                    "SMA device at %s became unavailable: %s",
                    self.config_entry.data.get("host"),
                    err,
                )
                self._was_available = False
            raise UpdateFailed(f"Error communicating with SMA device: {err}") from err
        if not self._was_available:
            _LOGGER.info(
                "SMA device at %s is now available",
                self.config_entry.data.get("host"),
            )
            self._was_available = True
        return self.device
