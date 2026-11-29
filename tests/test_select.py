"""Tests for UhomeLockModeSelect."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.exceptions import HomeAssistantError
from utec_client.devices.device_const import DeviceCapability, DeviceCommand
from utec_client.exceptions import DeviceError

from custom_components.u_tec.const import DOMAIN
from custom_components.u_tec.select import (
    LOCK_MODE_OPTIONS,
    UhomeLockModeSelect,
    async_setup_entry,
)
from tests.common import make_config_entry, make_fake_lock, make_fake_switch


@pytest.fixture
def coord_with_lock(hass):
    entry = make_config_entry()
    entry.add_to_hass(hass)
    lock = make_fake_lock("lock-1", lock_mode="Normal")
    lock.send_command = AsyncMock(return_value=None)
    coord = MagicMock()
    coord.devices = {"lock-1": lock}
    coord.config_entry = entry
    coord.poll_healthy_enough = True
    coord.async_request_refresh = AsyncMock(return_value=None)
    coord.data = {}
    return coord, lock


def test_unique_id_name_and_options(coord_with_lock):
    coord, _lock = coord_with_lock
    ent = UhomeLockModeSelect(coord, "lock-1")
    assert ent.unique_id == f"{DOMAIN}_lock_mode_lock-1"
    assert ent.name == "Fake Lock Lock mode"
    assert ent.options == ["Normal", "Passage", "Locked"]


@pytest.mark.parametrize("mode", ["Normal", "Passage", "Locked"])
def test_current_option_reflects_device(coord_with_lock, mode):
    coord, lock = coord_with_lock
    lock.lock_mode = mode
    ent = UhomeLockModeSelect(coord, "lock-1")
    assert ent.current_option == mode


@pytest.mark.parametrize("mode", [None, "normal", "Unknown"])
def test_current_option_unknown_is_none(coord_with_lock, mode):
    coord, lock = coord_with_lock
    lock.lock_mode = mode
    ent = UhomeLockModeSelect(coord, "lock-1")
    assert ent.current_option is None


@pytest.mark.parametrize(
    ("option", "value"), [("Normal", 0), ("Passage", 1), ("Locked", 2)]
)
async def test_select_option_sends_set_mode(coord_with_lock, option, value):
    coord, lock = coord_with_lock
    ent = UhomeLockModeSelect(coord, "lock-1")

    await ent.async_select_option(option)

    lock.send_command.assert_awaited_once_with(
        DeviceCommand(
            capability=DeviceCapability.LOCK,
            name="setMode",
            arguments={"mode": value},
        )
    )
    coord.async_request_refresh.assert_awaited_once()


async def test_set_mode_payload_matches_openapi(coord_with_lock):
    """The command dict must match the OpenAPI 'Lock Mode Setting' example."""
    coord, lock = coord_with_lock
    ent = UhomeLockModeSelect(coord, "lock-1")

    await ent.async_select_option("Passage")

    sent: DeviceCommand = lock.send_command.await_args.args[0]
    assert sent.to_dict() == {
        "capability": "st.lock",
        "name": "setMode",
        "arguments": {"mode": 1},
    }


async def test_select_option_device_error_raises(coord_with_lock):
    coord, lock = coord_with_lock
    lock.send_command.side_effect = DeviceError("boom")
    ent = UhomeLockModeSelect(coord, "lock-1")

    with pytest.raises(HomeAssistantError, match="Failed to set lock mode"):
        await ent.async_select_option("Passage")
    coord.async_request_refresh.assert_not_awaited()


async def test_select_unsupported_option_raises(coord_with_lock):
    coord, lock = coord_with_lock
    ent = UhomeLockModeSelect(coord, "lock-1")

    with pytest.raises(HomeAssistantError, match="Unsupported lock mode"):
        await ent.async_select_option("Vacation")
    lock.send_command.assert_not_awaited()


@pytest.mark.parametrize(
    ("healthy", "device_available", "expected"),
    [(True, True, True), (False, True, False), (True, False, False)],
)
def test_available(coord_with_lock, healthy, device_available, expected):
    coord, lock = coord_with_lock
    coord.poll_healthy_enough = healthy
    lock.available = device_available
    ent = UhomeLockModeSelect(coord, "lock-1")
    assert ent.available is expected


async def test_setup_entry_adds_only_locks_and_new_devices(hass, coord_with_lock):
    coord, _lock = coord_with_lock
    coord.devices["sw-1"] = make_fake_switch("sw-1")
    entry = coord.config_entry
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {"coordinator": coord}
    added: list = []

    def _add(entities):
        added.extend(entities)

    await async_setup_entry(hass, entry, _add)
    assert [e.unique_id for e in added] == [f"{DOMAIN}_lock_mode_lock-1"]

    # A newly discovered lock is added once; existing ones are not duplicated.
    coord.devices["lock-2"] = make_fake_lock("lock-2", lock_mode="Normal")
    from homeassistant.helpers.dispatcher import async_dispatcher_send

    from custom_components.u_tec.const import SIGNAL_NEW_DEVICE

    async_dispatcher_send(hass, SIGNAL_NEW_DEVICE)
    await hass.async_block_till_done()
    assert [e.unique_id for e in added] == [
        f"{DOMAIN}_lock_mode_lock-1",
        f"{DOMAIN}_lock_mode_lock-2",
    ]


def test_options_cover_every_api_mode():
    from utec_client.devices.device_const import LockMode

    assert set(LOCK_MODE_OPTIONS.values()) == set(LockMode)
