"""Devices discovered after setup get entities on every device platform.

Regression: if device discovery failed at startup (e.g. the U-tec API was
returning 500s), the lock, light and switch platforms never created entities
for devices a later discovery run found, while select, sensor and
binary_sensor did. Locks stayed as restored, unavailable placeholders.
"""

from unittest.mock import MagicMock

import pytest
from homeassistant.helpers.dispatcher import async_dispatcher_send

from custom_components.u_tec import light, lock, switch
from custom_components.u_tec.const import DOMAIN, SIGNAL_NEW_DEVICE
from tests.common import (
    make_config_entry,
    make_fake_light,
    make_fake_lock,
    make_fake_switch,
)

PLATFORMS = [
    pytest.param(lock, make_fake_lock, make_fake_switch, id="lock"),
    pytest.param(light, make_fake_light, make_fake_lock, id="light"),
    pytest.param(switch, make_fake_switch, make_fake_lock, id="switch"),
]


def _setup_coordinator(hass):
    entry = make_config_entry()
    entry.add_to_hass(hass)
    coord = MagicMock()
    coord.devices = {}
    coord.config_entry = entry
    coord.last_update_success = True
    coord.consecutive_update_failures = 0
    coord.poll_healthy_enough = True
    coord.data = {}
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {"coordinator": coord}
    return entry, coord


@pytest.mark.parametrize(("platform", "make_device", "make_other"), PLATFORMS)
async def test_device_discovered_after_setup_is_added_once(
    hass, platform, make_device, make_other
):
    entry, coord = _setup_coordinator(hass)
    added: list = []

    # Startup discovery failed: no devices known yet.
    await platform.async_setup_entry(hass, entry, added.extend)
    assert added == []

    # A later discovery run finds this platform's device and another kind.
    coord.devices["dev-1"] = make_device("dev-1")
    coord.devices["other-1"] = make_other("other-1")
    async_dispatcher_send(hass, SIGNAL_NEW_DEVICE)
    await hass.async_block_till_done()
    assert [e._device.device_id for e in added] == ["dev-1"]

    # The coordinator signals once per new device; nothing is duplicated.
    async_dispatcher_send(hass, SIGNAL_NEW_DEVICE)
    await hass.async_block_till_done()
    assert [e._device.device_id for e in added] == ["dev-1"]


@pytest.mark.parametrize(("platform", "make_device", "make_other"), PLATFORMS)
async def test_devices_known_at_setup_are_not_added_again(
    hass, platform, make_device, make_other
):
    entry, coord = _setup_coordinator(hass)
    coord.devices["dev-1"] = make_device("dev-1")
    added: list = []

    await platform.async_setup_entry(hass, entry, added.extend)
    assert [e._device.device_id for e in added] == ["dev-1"]

    coord.devices["dev-2"] = make_device("dev-2")
    async_dispatcher_send(hass, SIGNAL_NEW_DEVICE)
    await hass.async_block_till_done()
    assert [e._device.device_id for e in added] == ["dev-1", "dev-2"]


@pytest.mark.parametrize(("platform", "make_device", "make_other"), PLATFORMS)
async def test_listener_removed_on_unload(hass, platform, make_device, make_other):
    entry, coord = _setup_coordinator(hass)
    added: list = []
    await platform.async_setup_entry(hass, entry, added.extend)

    for unsub in list(entry._on_unload or []):
        unsub()
    coord.devices["dev-1"] = make_device("dev-1")
    async_dispatcher_send(hass, SIGNAL_NEW_DEVICE)
    await hass.async_block_till_done()
    assert added == []
