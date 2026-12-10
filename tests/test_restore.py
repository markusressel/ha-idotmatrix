"""Tests of what the entities keep over a restart, and of a display that restarts by itself."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    mock_restore_cache,
    mock_restore_cache_with_extra_data,
)

from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers.restore_state import async_get as async_get_restore_data

from .conftest import LIGHT

CLOCK_LIGHT = "light.idm_123456_clock"
FLIP = "switch.idm_123456_flip_display"
CLOCK_STYLE = "select.idm_123456_clock_style"
NIGHT_BRIGHTNESS = "number.idm_123456_night_mode_brightness"
NIGHT_START = "time.idm_123456_night_mode_start"
MESSAGE = "text.idm_123456_message"

LIGHT_OFF = {"is_on": False, "brightness": 100, "rgb_color": [1, 2, 3], "mode": "light", "effect": None}


async def _setup(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()


def _stored(hass: HomeAssistant, entity_id: str) -> dict:
    """What Home Assistant would write to its storage for an entity now."""
    stored = {state.state.entity_id: state for state in async_get_restore_data(hass).async_get_stored_states()}
    return stored[entity_id].extra_data.as_dict()


@pytest.mark.usefixtures("client", "reachable")
async def test_a_light_that_was_off_stays_off_when_it_was_unavailable_when_home_assistant_stopped(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    # GIVEN the light was off, and unavailable when Home Assistant stored its state
    mock_restore_cache_with_extra_data(hass, [(State(LIGHT, STATE_UNAVAILABLE), LIGHT_OFF)])

    await _setup(hass, config_entry)

    # THEN it is off, with its brightness and color
    state = hass.states.get(LIGHT)
    assert state.state == STATE_OFF
    assert config_entry.runtime_data.state.brightness == 100
    assert config_entry.runtime_data.state.rgb_color == (1, 2, 3)


@pytest.mark.usefixtures("client", "reachable")
async def test_a_light_that_was_on_stays_on_when_it_was_unavailable_when_home_assistant_stopped(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    mock_restore_cache_with_extra_data(hass, [(State(LIGHT, STATE_UNAVAILABLE), {**LIGHT_OFF, "is_on": True})])

    await _setup(hass, config_entry)

    assert hass.states.get(LIGHT).state == STATE_ON


@pytest.mark.usefixtures("client", "reachable")
async def test_without_stored_data_an_unavailable_state_keeps_the_default(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """Versions up to 2.1.0 stored only the state, which turned "unavailable" into "off"."""
    mock_restore_cache(hass, [State(LIGHT, STATE_UNAVAILABLE)])

    await _setup(hass, config_entry)

    assert hass.states.get(LIGHT).state == STATE_ON


@pytest.mark.usefixtures("client", "reachable")
async def test_without_stored_data_a_real_state_is_restored(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    mock_restore_cache(hass, [State(LIGHT, STATE_OFF)])

    await _setup(hass, config_entry)

    assert hass.states.get(LIGHT).state == STATE_OFF


@pytest.mark.usefixtures("client", "reachable")
async def test_broken_stored_data_keeps_the_default(
    hass: HomeAssistant, config_entry: MockConfigEntry, caplog: pytest.LogCaptureFixture
) -> None:
    mock_restore_cache_with_extra_data(hass, [(State(LIGHT, STATE_OFF), {"is_on": False, "brightness": "much"})])

    await _setup(hass, config_entry)

    assert hass.states.get(LIGHT).state == STATE_ON
    assert "Could not restore light.idm_123456" in caplog.text


@pytest.mark.usefixtures("client", "reachable")
async def test_every_entity_restores_its_stored_data(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    # GIVEN stored data of every kind of entity, all of them unavailable when it was stored
    unavailable = STATE_UNAVAILABLE
    mock_restore_cache_with_extra_data(
        hass,
        [
            (State(LIGHT, unavailable), LIGHT_OFF),
            (State(CLOCK_LIGHT, unavailable), {"clock_color": [10, 20, 30]}),
            (State(FLIP, unavailable), {"is_on": True}),
            (State(CLOCK_STYLE, unavailable), {"option": "checkers"}),
            (State(NIGHT_BRIGHTNESS, unavailable), {"value": 42}),
            (State(NIGHT_START, unavailable), {"value": "21:30:00"}),
            (State(MESSAGE, unavailable), {"value": "hello"}),
        ],
    )

    await _setup(hass, config_entry)

    # THEN all of it is back
    state = config_entry.runtime_data.state
    assert state.clock_color == (10, 20, 30)
    assert state.flipped is True
    assert state.clock_style == "checkers"
    assert state.night_brightness == 42
    assert state.night_start.isoformat() == "21:30:00"
    assert hass.states.get(MESSAGE).state == "hello"
    # the mode is kept by the main light, not by the clock style
    assert state.mode == "light"


async def test_the_stored_data_follows_the_display_while_it_is_unavailable(
    hass: HomeAssistant, setup: MockConfigEntry
) -> None:
    # GIVEN a light that is turned off
    await hass.services.async_call("light", "turn_off", {"entity_id": LIGHT}, blocking=True)

    # WHEN the display can not be reached any more
    setup.runtime_data.async_gone()
    await hass.async_block_till_done()
    assert hass.states.get(LIGHT).state == STATE_UNAVAILABLE

    # THEN what is stored is still "off", not "unavailable"
    assert _stored(hass, LIGHT)["is_on"] is False


async def test_after_a_dropped_connection_the_display_is_unavailable_until_it_has_its_state_again(
    hass: HomeAssistant, setup: MockConfigEntry, client: MagicMock
) -> None:
    # GIVEN a light that is off and connected
    await hass.services.async_call("light", "turn_off", {"entity_id": LIGHT}, blocking=True)
    listener = client.add_connection_listener.call_args.args[0]
    await listener.on_connected()
    await hass.async_block_till_done()
    client.common.turn_off.reset_mock()
    client.common.set_brightness.reset_mock()

    # WHEN the connection drops (f.e. the display restarted)
    await listener.on_disconnected()
    await hass.async_block_till_done()

    # THEN it is unavailable
    assert hass.states.get(LIGHT).state == STATE_UNAVAILABLE

    # WHEN it is connected again
    await listener.on_connected()
    await hass.async_block_till_done()

    # THEN the screen got the assumed state, the brightness first, and the light is off again
    client.common.set_brightness.assert_awaited_once()
    client.common.turn_off.assert_awaited_once()
    client.common.turn_on.assert_not_awaited()
    assert hass.states.get(LIGHT).state == STATE_OFF


async def test_every_connection_sends_the_assumed_screen_state(
    hass: HomeAssistant, setup: MockConfigEntry, client: MagicMock
) -> None:
    await hass.services.async_call("light", "turn_on", {"entity_id": LIGHT, "brightness": 128}, blocking=True)
    client.common.turn_on.reset_mock()

    await client.add_connection_listener.call_args.args[0].on_connected()
    await hass.async_block_till_done()

    client.common.set_brightness.assert_awaited_with(50)
    client.common.turn_on.assert_awaited_once()
    assert hass.states.get(LIGHT).state == STATE_ON


async def test_a_dropped_connection_is_restored_by_itself(
    hass: HomeAssistant, setup: MockConfigEntry, client: MagicMock
) -> None:
    listener = client.add_connection_listener.call_args.args[0]
    client.connect = AsyncMock(side_effect=listener.on_connected)
    await listener.on_connected()

    with patch("custom_components.idotmatrix.device.RECONNECT_MIN_DELAY", 0):
        await listener.on_disconnected()
        for _ in range(10):
            await asyncio.sleep(0)
        await hass.async_block_till_done()

    client.connect.assert_awaited_once()
    assert hass.states.get(LIGHT).state == STATE_ON


async def test_a_connection_that_the_integration_closes_keeps_the_display_available(
    hass: HomeAssistant, setup: MockConfigEntry, client: MagicMock
) -> None:
    """The idle timeout closes the connection, the display is still there."""
    listener = client.add_connection_listener.call_args.args[0]
    await listener.on_connected()
    client.disconnect = AsyncMock(side_effect=listener.on_disconnected)

    await setup.runtime_data._async_close()
    await hass.async_block_till_done()

    assert hass.states.get(LIGHT).state == STATE_ON
    assert setup.runtime_data._reconnect_task is None


async def test_a_connected_display_that_the_scanners_lose_stays_available(
    hass: HomeAssistant, setup: MockConfigEntry, client: MagicMock
) -> None:
    """A connected display does not advertise, so the scanners lose it while it works."""
    await client.add_connection_listener.call_args.args[0].on_connected()

    setup.runtime_data.async_gone()
    await hass.async_block_till_done()

    assert hass.states.get(LIGHT).state == STATE_ON
