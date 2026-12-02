# Uhome (U-Tec)

Home Assistant control for U-Tec locks, lights, switches, and sensors through the Uhome API.

| | |
| --- | --- |
| Devices | Locks, lights, switches, Wi-Fi smart plugs |
| Talks to | U-Tec cloud API, plus an optional webhook or Nabu Casa cloudhook |
| Install | [HACS](#install) custom integration |
| Credentials | Xthings Home app, My Account → OpenAPI |

## What you get

- Lock, unlock, and passage-mode state
- Lock mode control (Normal, Passage) through a select entity per lock
- Door state, when the lock has a door sensor
- Battery level and battery status
- On and off for switches, plugs, and bulbs that expose the switch capability
- SwitchLevel for dimming until U-Tec ships a real light capability
- Adaptive Aggressive confirmation for locks when a push never arrives
- Unknown lock state when the API has no recognized locked/unlocked report

The U-Tec API does not currently expose Wi-Fi bridge modules or Air Portal devices.

## Lock state

The lock entity shows locked or unlocked only when the API reports a recognized state. If that report is missing or unrecognized, Home Assistant shows the lock as unknown rather than assuming it is unlocked, provided the device and coordinator are available. Missing or offline device health makes the entity unavailable, even when a lock position is present. An available lock reporting a jammed condition shows Home Assistant's jammed state, which takes precedence over an unknown position. The diagnostic `lock_state` attribute remains the device's raw reported state.

With optimistic lock updates enabled, a lock or unlock command is shown immediately while the integration waits for device confirmation. A matching report confirms it; an unknown or partial report neither confirms nor contradicts it. Optimism is bounded by the integration's existing grace period and may also be cleared by a definite contradictory push. Updates are callback-driven, so this is not a promise of an exact timer or webhook delivery time.

## Lock mode

Each lock gets a `select` entity named `<lock> Lock mode` with the options Normal and Passage. Choosing an option sends the OpenAPI `st.lock` command `setMode` (0 = Normal, 1 = Passage) through `utec-client`, then refreshes the lock's state. The current option comes from the lock's reported `lockMode`. It shows as unknown until the API reports a mode, or while the lock is in the API's third mode, Locked (2), which isn't offered yet because its behavior hasn't been confirmed on hardware.

Passage keeps the lock unlocked and stops auto-lock, which is useful on locks whose auto-lock cannot be turned off. A lock in Passage ignores lock and unlock commands, so set it back to Normal before locking it. For example, an automation that locks up at night should select Normal first, then call `lock.lock`.

## Adaptive Aggressive

U-Tec can register a webhook or a Nabu Casa cloudhook. Those pushes often never arrive, so Home Assistant otherwise learns a lock or unlock only on the next idle poll.

Adaptive Aggressive is off until you turn it on. After a lock or unlock from Home Assistant it polls only that lock:

1. The command is sent as usual.
2. A confirmation burst polls at the Fibonacci delays from `ADAPTIVE_AGGRESSIVE_INITIAL_DELAY` and `ADAPTIVE_AGGRESSIVE_MAX_ATTEMPTS`. Today that is 1s, 2s, 3s, 5s, 8s.
3. The burst stops when the API reports the commanded state, a push carrying `st.lock` matches it, the attempt cap is reached, or the next delay would be at least the idle poll interval.
4. Lights, switches, and every other device stay on the idle interval. Passage mode is skipped, because the lock ignores the command.

A confirmed burst is remembered for one idle interval, capped at `CONFIRMATION_WINDOW_CAP` (60 seconds). A later poll or push that contradicts that confirmation is not applied. The burst is re-armed and the fresh poll wins. A new lock or unlock clears the confirmation, so the new command is not treated as a contradiction. A battery or door push cannot confirm a burst.

If the burst gives up, the integration logs a warning and fires `u_tec_lock_command_failed` with `device_id`, `expected_locked`, `attempts`, and `reason`. Burst polls use their own signal, so optimistic lock updates keep their grace period instead of flickering on the first poll.

Debug progress is under `custom_components.u_tec`.

### Recommended lock settings

- Polling interval: 20 seconds. Kind to the API, and still long enough for the full confirmation sequence.
- Optimistic updates for locks: off. Show what the API confirmed.
- Adaptive Aggressive: on, for every lock or only the ones you operate from Home Assistant.

Configure → Adaptive Aggressive, after the integration is set up.

## Install

### HACS

1. In HACS, add this repository as an integration.
2. Search for U-Tec and install it.
3. Restart Home Assistant.

### Manual

Copy `custom_components/u_tec` into your Home Assistant `custom_components` directory and restart.

## Credentials

You need API credentials before setup. They come from the Xthings Home app (formerly U-Home), version 3.5.5 or later. No developer-portal request.

1. Open the Xthings Home app and go to My Account.
2. Tap OpenAPI.
3. Activate OpenAPI, choose your role and products, then tap Activate Openapi.

![Steps to enable OpenAPI in the app](images/api_enable_steps.png)

Set `RedirectUri` to `https://my.home-assistant.io/redirect/oauth` exactly. Do not replace the hostname. Confirm `Scope` is `OpenAPI`, then save.

![API credentials screen](images/api_credentials.png)

The integration needs the Client ID and Client Secret. Details are in the [Developer API documentation](https://doc.api.u-tec.com/#intro). API problems go to [Xthings support](https://developer.xthings.com/hc/en-us/requests/new). See [issue #36](https://github.com/LF2b2w/Uhome-HA/issues/36) for the credential flow. Screenshots courtesy of @geofox784.

Home Assistant must know its own URL before the next step. Settings → System → Network, and set the Home Assistant URL. A local install is usually `http://homeassistant.local:8123`. Push delivery also needs external access, normally Nabu Casa.

## Configure

1. Settings → Devices & services → Integrations.
2. Add integration, search for U-Tec, and enter the Client ID and Client Secret.
3. Sign in on the U-Tec [OAuth page](https://oauth.u-tec.com/login/auth) and authorize the connection.
4. Link the account when Home Assistant asks.

Rotate credentials from the integration's Reconfigure action. You do not need to remove the integration. Polling interval, optimistic updates, and Adaptive Aggressive are on Configure after setup.

## Help

Questions and setup notes live in the [FAQ discussion](https://github.com/LF2b2w/Uhome-HA/discussions/2). Bugs go on [Issues](https://github.com/LF2b2w/Uhome-HA/issues). Pull requests are welcome.

MIT licensed. See [LICENSE](./LICENSE).

Made by @LF2b2w.
