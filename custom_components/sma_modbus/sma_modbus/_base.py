"""Common base for SMA Modbus components.

SMA devices expose their measurements as Modbus *input
registers* (function code 4). Every component in this library reads from that
space, so the base class fixes ``register_space = "input"`` once here.

Some SMA devices serve their Type Label block (vendor, serial, firmware) on a
different Modbus unit ID than their measurement registers. The Sunny Home
Manager, for example, answers measurements on unit 2 but its Type Label on
unit 1. Subclasses declare which fields live on a non-default unit through
``field_unit_ids``; the base class then splits the read across the units and
merges the decoded values transparently.
"""

import logging
from enum import IntEnum
from typing import ClassVar

from modbus_connection import IllegalDataAddressError, ModbusConnection
from modbus_connection.model import Component, ManualComponent
from modbus_connection.model.fields import RegisterField

_LOGGER = logging.getLogger(__name__)

_IDENTITY = {"serial_number", "vendor", "device_class", "device_type"}

# Release-type code -> suffix letter, per "SMA Firmware Data Formats".
_RELEASE_TYPES = {0: "N", 1: "E", 2: "A", 3: "B", 4: "R", 5: "S"}


def decode_firmware_version(raw: int) -> str:
    """Decode an SMA firmware DWORD into ``Major.Minor.Build.Suffix``.

    Bytes 1-2 are BCD-coded Major.Minor, byte 3 is Build (binary), byte 4
    is the release-type code.  See "SMA Firmware Data Formats" in the SMA
    Modbus Technical Information.
    """
    major = (raw >> 24) & 0xFF
    minor = (raw >> 16) & 0xFF
    build = (raw >> 8) & 0xFF
    release_code = raw & 0xFF
    # BCD decode: each nibble is a decimal digit.
    major_dec = (major >> 4) * 10 + (major & 0x0F)
    minor_dec = (minor >> 4) * 10 + (minor & 0x0F)
    suffix = _RELEASE_TYPES.get(release_code, str(release_code))
    return f"{major_dec}.{minor_dec:02d}.{build}.{suffix}"


class Vendor(IntEnum):
    """Manufacturer (Nameplate.Vendor, register 30055)."""

    SMA = 461


class SystemStatus(IntEnum):
    """SMA system status (Operation.Health, register 30201)."""

    FAULT = 35
    OFF = 303
    OK = 307
    WARNING = 455


class SmaComponent(Component):
    """An SMA device modelled on its input-register block.

    Subclasses declare one typed field per measurement and a ``register_ranges``
    tuple naming the contiguous register blocks the device actually answers.
    The read planner then fetches each block in a single request and never
    bridges a gap the device does not serve.

    Fields that live on a different Modbus unit ID than ``default_unit_id``
    are declared normally (as class-level descriptors) and listed in
    ``field_unit_ids``.  The constructor removes them from the primary read
    plan and routes them to a :class:`~modbus_connection.model.ManualComponent`
    on the correct unit; ``async_update`` reads both and merges the values,
    so the descriptors still resolve transparently.
    """

    register_space = "input"

    # The unit ID this device's measurement registers answer on.
    default_unit_id: int = 3

    # Fields served on a unit ID other than ``default_unit_id``.
    # Subclasses override: ``{"field_name": unit_id, ...}``
    field_unit_ids: ClassVar[dict[str, int]] = {}

    def __init__(
        self,
        connection: ModbusConnection,
        unit_id: int | None = None,
    ) -> None:
        """Initialize the SMA component.

        ``unit_id`` overrides ``default_unit_id`` when the caller needs to
        target a specific unit (e.g. for testing).
        """
        self._selected: set[str] | None = None
        self._groups_by_field: dict[tuple[str, ...], ManualComponent] = {}
        self.unsupported_fields: set[str] = set()
        uid = unit_id if unit_id is not None else self.default_unit_id
        super().__init__(connection.for_unit(uid))

        # Group cross-unit fields by their target unit ID.
        by_unit: dict[int, list[str]] = {}
        for name, target_uid in self.field_unit_ids.items():
            if target_uid != uid:
                by_unit.setdefault(target_uid, []).append(name)

        # Remove cross-unit fields from the primary component so it does not
        # try to read registers the primary unit does not serve.
        if by_unit:
            cross_unit_names = {n for names in by_unit.values() for n in names}
            self.restrict_fields(
                name for name in self.declared_fields if name not in cross_unit_names
            )

        # Build a ManualComponent for each extra unit ID.
        self._extras: dict[int, ManualComponent] = {}
        for target_uid, names in by_unit.items():
            extra = ManualComponent(connection.for_unit(target_uid))
            for name in names:
                field = self.declared_fields[name]
                assert isinstance(field, RegisterField)
                extra.add(name, field, space="input")
            self._extras[target_uid] = extra

    def _group(self, names: tuple[str, ...]) -> ManualComponent:
        """Plan input reads without bridging gaps left by disabled sensors."""
        group = ManualComponent(self.modbus_unit, max_gap=1)
        for name in names:
            field = self.declared_fields[name]
            assert isinstance(field, RegisterField)
            group.add(name, field, space="input")
        return group

    def select_measurements(self, names: set[str], *, rebuild: bool = False) -> None:
        """Keep identity mandatory and read enabled measurements independently.

        Standalone library users who never select a subset retain the original
        full read plan. Home Assistant selects before the first refresh.
        """
        if not rebuild and self._selected == names:
            return
        if self._selected is None:
            self.restrict_fields(_IDENTITY.intersection(self.resolved_fields))
        self._selected = set(names)
        optional = names.union({"firmware_version"} & self.declared_fields.keys())
        self._groups_by_field.clear()
        # Never combine two blocks that a device declares separately.
        for start, end in type(self).register_ranges:
            keys = tuple(
                key
                for key, field in self.declared_fields.items()
                if key in optional
                and key not in self.unsupported_fields
                and start <= field.address <= end
            )
            if keys:
                self._groups_by_field[keys] = self._group(keys)

    async def _read_measurements(self, keys: tuple[str, ...]) -> None:
        """Split a refused range and cache only definite illegal addresses."""
        group = self._groups_by_field[keys]
        try:
            values = await group.async_update(notify=False)
        except IllegalDataAddressError:
            del self._groups_by_field[keys]
            if len(keys) == 1:
                key = keys[0]
                self._values.pop(key, None)
                self.unsupported_fields.add(key)
                _LOGGER.warning("Unsupported SMA input register for %s", key)
                return
            # Install both halves before reading either so a transport error
            # cannot silently remove unread fields from the next refresh.
            mid = len(keys) // 2
            left, right = keys[:mid], keys[mid:]
            self._groups_by_field[left] = self._group(left)
            self._groups_by_field[right] = self._group(right)
            await self._read_measurements(left)
            await self._read_measurements(right)
        else:
            self._values.update(values)

    async def async_update(self, *, notify: bool = True) -> None:
        """Read identity and measurements, failing the poll on transport errors."""
        await super().async_update(notify=False)
        for extra in self._extras.values():
            await extra.async_update(notify=False)
            self._values.update(extra.values)
        for keys in tuple(self._groups_by_field):
            await self._read_measurements(keys)
        if notify:
            self.notify()
