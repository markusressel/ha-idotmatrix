"""Base entity of the iDotMatrix integration."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import State, callback
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.restore_state import ExtraStoredData, RestoreEntity

from .const import DOMAIN, MANUFACTURER, screen_size_name
from .device import IDotMatrixDevice


_LOGGER = logging.getLogger(__name__)


class IDotMatrixStoredData(ExtraStoredData):
    """What an entity keeps over a restart, taken from the assumed state of the display."""

    def __init__(self, data: dict[str, Any]) -> None:
        self.data = data

    def as_dict(self) -> dict[str, Any]:
        return self.data


class IDotMatrixEntity(RestoreEntity, Entity):
    """An entity of an iDotMatrix display. The state is assumed, the device does not report it."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    # The state is assumed, but with assumed_state Home Assistant shows two buttons with lightning icons instead of
    # one toggle for lights and switches, which looks wrong for a display that follows its commands reliably.
    _attr_assumed_state = False

    def __init__(self, device: IDotMatrixDevice, key: str) -> None:
        self._device = device
        self._attr_unique_id = f"{device.address}_{key}"
        self._attr_device_info = DeviceInfo(
            connections={(CONNECTION_BLUETOOTH, device.address)},
            name=device.name,
            manufacturer=MANUFACTURER,
            model=screen_size_name(device.screen_size),
            sw_version=device.firmware_version,
        )

    async def async_added_to_hass(self) -> None:
        """Restore the assumed state and listen to changes of it."""
        await super().async_added_to_hass()
        await self._async_restore()
        self.async_on_remove(self._device.add_listener(self._handle_state_changed))

    async def _async_restore(self) -> None:
        """
        Restores what the display showed before the restart. The stored data is taken from the assumed state, which
        keeps the last value while the display is unavailable. The state that Home Assistant stores is not used for
        that: it is "unavailable" when the display could not be reached or the entity was disabled at that moment, which
        turned a light that was on into one that is off. It is only used when there is no stored data yet (versions up
        to 2.1.0), and only if it is a real value.
        """
        extra = await self.async_get_last_extra_data()
        data = extra.as_dict() if extra is not None else None
        try:
            if data:
                self._restore_data(data)
            elif (last_state := await self.async_get_last_state()) is not None and last_state.state not in (
                STATE_UNAVAILABLE,
                STATE_UNKNOWN,
            ):
                self._restore(last_state)
        except (TypeError, ValueError, KeyError):
            _LOGGER.warning("Could not restore %s, it keeps its default", self.entity_id, exc_info=True)

    @property
    def extra_restore_state_data(self) -> IDotMatrixStoredData | None:
        data = self._stored_data()
        return None if data is None else IDotMatrixStoredData(data)

    def _stored_data(self) -> dict[str, Any] | None:
        """What is kept over a restart (JSON values). Entities that keep state override it."""
        return None

    def _restore_data(self, data: dict[str, Any]) -> None:
        """Restores what `_stored_data` returned before the restart."""

    @property
    def available(self) -> bool:
        """Unavailable while the display can not be reached, e.g. without power."""
        return self._device.available

    def _restore(self, last_state: State) -> None:
        """Restores the entity from the last state of Home Assistant, before there was stored data."""

    @callback
    def _handle_state_changed(self) -> None:
        self.async_write_ha_state()
