"""Support for Uhome switches."""

from datetime import datetime
from typing import Any, cast
import logging

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util
from utec_client.devices.switch import Switch as UhomeSwitch
from utec_client.exceptions import DeviceError

from .const import (
    CONF_OPTIMISTIC_SWITCHES,
    DOMAIN,
    OPTIMISTIC_TIMEOUT,
    SIGNAL_DEVICE_UPDATE,
    SIGNAL_NEW_DEVICE,
    is_optimistic_enabled,
    push_asserts_state,
)
from .coordinator import UhomeDataUpdateCoordinator

# define our own logger so we don't import the private internal logger, and instead use a module logger
_LOGGER = logging.getLogger(__name__)

# The optimistic timeout and push-clear handling below mirrors lock.py, which
# was verified on real hardware. The switch path uses the same logic but is
# unverified on a live U-Tec switch. https://github.com/LF2b2w/Uhome-HA/issues/58


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Uhome switch based on a config entry."""
    coordinator: UhomeDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id][
        "coordinator"
    ]

    added: set[str] = set()

    @callback
    def _add_new_switchs() -> None:
        # Devices can be discovered after setup, e.g. when the API was failing
        # at startup and a later discovery run finds them. Add each one once.
        new_entities = []
        for device_id, device in coordinator.devices.items():
            if not isinstance(device, UhomeSwitch) or device_id in added:
                continue
            added.add(device_id)
            new_entities.append(UhomeSwitchEntity(coordinator, device_id))
        if new_entities:
            async_add_entities(new_entities)

    _add_new_switchs()
    entry.async_on_unload(
        async_dispatcher_connect(hass, SIGNAL_NEW_DEVICE, _add_new_switchs)
    )


class UhomeSwitchEntity(CoordinatorEntity, SwitchEntity):
    """Representation of a Uhome switch."""

    _optimistic_is_on: bool | None = None
    _optimistic_set_at: datetime | None = None

    def __init__(self, coordinator: UhomeDataUpdateCoordinator, device_id: str) -> None:
        """Initialize the switch."""
        super().__init__(coordinator)
        self._device = cast(UhomeSwitch, coordinator.devices[device_id])
        self._attr_unique_id = f"{DOMAIN}_{device_id}"
        self._attr_name = self._device.name
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, self._device.device_id)},
            name=self._device.name,
            manufacturer=self._device.manufacturer,
            model=self._device.model,
            hw_version=self._device.hw_version,
        )
        self._attr_has_entity_name = True
        self._optimistic_is_on: bool | None = None
        self._optimistic_set_at: datetime | None = None

    def _is_optimistic(self) -> bool:
        """Return True if optimistic updates apply to this device."""
        return is_optimistic_enabled(
            self.coordinator.config_entry.options,
            CONF_OPTIMISTIC_SWITCHES,
            self._device.device_id,
        )

    @property
    def available(self) -> bool:
        """Return True if entity is available.

        Unavailable only when the device is offline or two consecutive polls failed.
        """
        return self.coordinator.poll_healthy_enough and self._device.available

    @property
    def is_on(self) -> bool:
        """Return true if switch is on."""
        if self._optimistic_is_on is not None:
            return self._optimistic_is_on
        return self._device.is_on

    @property
    def assumed_state(self) -> bool:
        """Return True if the current reported state is optimistic and unconfirmed."""
        return self._is_optimistic() and self._optimistic_is_on is not None

    def _handle_coordinator_update(self) -> None:
        """Handle updated data from coordinator, clearing optimistic state.

        Optimism is held while the device catches up, but only for
        OPTIMISTIC_TIMEOUT -- otherwise a command the device never fulfils
        would pin the entity indefinitely. See lock.py for the reproduced case.
        """
        if self._optimistic_is_on is not None:
            if self._optimistic_is_on == self._device.is_on:
                self._optimistic_is_on = None
                self._optimistic_set_at = None
            elif self._optimistic_set_at is None:
                # Optimistic value with no timestamp: start the clock rather
                # than clearing, so the grace period is preserved.
                self._optimistic_set_at = dt_util.utcnow()
            elif dt_util.utcnow() - self._optimistic_set_at > OPTIMISTIC_TIMEOUT:
                _LOGGER.debug(
                    "Optimistic state for %s unconfirmed after %s; trusting device",
                    self._device.device_id,
                    OPTIMISTIC_TIMEOUT,
                )
                self._optimistic_is_on = None
                self._optimistic_set_at = None
            # else: still within the grace period
        super()._handle_coordinator_update()

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the switch on."""
        _LOGGER.debug("Turning on switch %s", self._device.device_id)
        try:
            await self._device.turn_on()
            if self._is_optimistic():
                self._optimistic_is_on = True
                self._optimistic_set_at = dt_util.utcnow()
                self.async_write_ha_state()
        except DeviceError as err:
            _LOGGER.error(
                "Failed to turn on switch %s: %s", self._device.device_id, err
            )
            raise HomeAssistantError(f"Failed to turn on switch: {err}") from err

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the switch off."""
        _LOGGER.debug("Turning off switch %s", self._device.device_id)
        try:
            await self._device.turn_off()
            if self._is_optimistic():
                self._optimistic_is_on = False
                self._optimistic_set_at = dt_util.utcnow()
                self.async_write_ha_state()
        except DeviceError as err:
            _LOGGER.error(
                "Failed to turn off switch %s: %s", self._device.device_id, err
            )
            raise HomeAssistantError(f"Failed to turn off switch: {err}") from err

    async def async_added_to_hass(self):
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
    def _handle_push_update(self, push_data):
        """Update device from push data, clearing optimistic state on disagreement.

        The coordinator applies the push to the device before dispatching, so
        self._device.is_on reflects the pushed state. We only act when the push
        actually carried switch state: pushes are full-state replaces and
        Switch.is_on falls back to False when the switch capability is absent,
        so a partial push must not be read as a spurious "off". A contradicting
        push then drops the optimism at once rather than waiting out
        OPTIMISTIC_TIMEOUT.
        """
        if (
            self._optimistic_is_on is not None
            and push_asserts_state(push_data, "st.switch", "switch")
            and self._optimistic_is_on != self._device.is_on
        ):
            self._optimistic_is_on = None
            self._optimistic_set_at = None
        self.async_write_ha_state()
