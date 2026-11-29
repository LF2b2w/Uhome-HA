"""Support for Uhome lock mode selection (Normal / Passage / Locked)."""

import logging
from typing import cast

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from utec_client.devices.device_const import DeviceCapability, DeviceCommand, LockMode
from utec_client.devices.lock import Lock as UhomeLock
from utec_client.exceptions import DeviceError

from .const import DOMAIN, SIGNAL_DEVICE_UPDATE, SIGNAL_NEW_DEVICE
from .coordinator import UhomeDataUpdateCoordinator

_LOGGER = logging.getLogger(__name__)

# Option labels match utec_client's Lock.lock_mode strings, so the current
# option can be read straight from the device without another mapping.
LOCK_MODE_OPTIONS: dict[str, LockMode] = {
    "Normal": LockMode.NORMAL,
    "Passage": LockMode.PASSAGE,
    "Locked": LockMode.LOCKED,
}

# OpenAPI st.lock command: setMode(mode), mode = enum[0, 1, 2].
# https://doc.api.u-tec.com/ -> Device Control Command -> Lock Mode Setting
SET_MODE_COMMAND = "setMode"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Uhome lock mode selects based on a config entry."""
    coordinator: UhomeDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id][
        "coordinator"
    ]
    added: set[str] = set()

    @callback
    def _add_new_locks() -> None:
        new_entities = []
        for device_id, device in coordinator.devices.items():
            if not isinstance(device, UhomeLock) or device_id in added:
                continue
            added.add(device_id)
            new_entities.append(UhomeLockModeSelect(coordinator, device_id))
        if new_entities:
            async_add_entities(new_entities)

    _add_new_locks()
    entry.async_on_unload(
        async_dispatcher_connect(hass, SIGNAL_NEW_DEVICE, _add_new_locks)
    )


class UhomeLockModeSelect(CoordinatorEntity, SelectEntity):
    """Select entity for a lock's working mode.

    Passage keeps the lock unlocked and suppresses auto-lock. While in Passage
    the lock ignores lock/unlock commands (see lock.py), so switching back to
    Normal is required before a lock command will take effect.
    """

    _attr_options = list(LOCK_MODE_OPTIONS)
    _attr_icon = "mdi:lock-clock"

    def __init__(self, coordinator: UhomeDataUpdateCoordinator, device_id: str) -> None:
        """Initialize the lock mode select."""
        super().__init__(coordinator)
        self._device = cast(UhomeLock, coordinator.devices[device_id])
        self._attr_unique_id = f"{DOMAIN}_lock_mode_{device_id}"
        self._attr_name = f"{self._device.name} Lock mode"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, self._device.device_id)},
            name=self._device.name,
            manufacturer=self._device.manufacturer,
            model=self._device.model,
            hw_version=self._device.hw_version,
        )

    @property
    def available(self) -> bool:
        """Return True if entity is available.

        Unavailable only when the device is offline or consecutive polls failed.
        """
        return self.coordinator.poll_healthy_enough and self._device.available

    @property
    def current_option(self) -> str | None:
        """Return the lock's current mode, or None if unknown."""
        mode = self._device.lock_mode
        return mode if mode in LOCK_MODE_OPTIONS else None

    async def async_select_option(self, option: str) -> None:
        """Set the lock's working mode."""
        if option not in LOCK_MODE_OPTIONS:
            raise HomeAssistantError(f"Unsupported lock mode: {option}")
        command = DeviceCommand(
            capability=DeviceCapability.LOCK,
            name=SET_MODE_COMMAND,
            arguments={"mode": int(LOCK_MODE_OPTIONS[option])},
        )
        _LOGGER.debug("Setting lock mode of %s to %s", self._device.device_id, option)
        try:
            await self._device.send_command(command)
        except DeviceError as err:
            _LOGGER.error(
                "Failed to set lock mode of %s: %s", self._device.device_id, err
            )
            raise HomeAssistantError(f"Failed to set lock mode: {err}") from err
        # The mode only reaches HA on the next read; fetch it now rather than
        # waiting for the regular poll interval.
        await self.coordinator.async_request_refresh()

    async def async_added_to_hass(self) -> None:
        """Register callbacks."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                f"{SIGNAL_DEVICE_UPDATE}_{self._device.device_id}",
                self._handle_push_update,
            )
        )

    @callback
    def _handle_push_update(self, _push_data) -> None:
        """Write state after a push update for this device."""
        self.async_write_ha_state()
