# Installation and Usage Guide

## Quick Start

**Note:** Your intercom requires firmware **2.40 or newer**. See the [compatibility table](README.md#supported-devices).

### 1. Installation

Copy the integration into your Home Assistant `config/custom_components/`:

```bash
cd /config
mkdir -p custom_components
cp -r /path/to/ha-2N-intercom/custom_components/2n_intercom custom_components/
```

(Or install via HACS — see [README.md](README.md#installation).)

### 2. Restart Home Assistant

Restart HA to pick up the new integration.

### 3. Add the integration

1. **Settings → Devices & Services → + Add Integration**
2. Search for **2N Intercom**
3. Run the multi-step wizard

Devices can also appear in **Settings > Devices & services > Discovered** via
**SSDP** on older firmware (including Control4 DS2 / DS2 Mini) or **mDNS
(Zeroconf)** on 2N OS 4.0, which no longer offers SSDP. Home Assistant must
receive multicast from the device's network. mDNS discovery requires the MAC
prefix `7C:1E:B3`; use manual setup if your device has a different prefix.

Start setup from **Discovered** to prefill the host and device name; HTTP API
credentials are still required. Existing entries follow IP-address changes only
after the integration verifies the device identity at the new address.
Discovery verification never sends Basic credentials over HTTP or unverified
HTTPS, even with the insecure opt-in; use Digest for automatic address updates
on those connections, or change the address in **Reconfigure**.

### 4. Configure

The wizard has two steps:

- **Connection** — host, username, password. Protocol (HTTPS/HTTP) and port (443/80) are auto-detected
- **Device** — display name, enable camera, enable doorbell, optional ringing account (peer)

**Control4 door stations:** the accounts are set up by the Control4 installer and owners usually don't know the passwords. Ask your dealer, or look them up in Control4 **Composer Pro** → the door station's driver → **Properties** → **Advanced**. See [README → Control4 door stations](README.md#control4-door-stations-rebranded-2n).

Relays are auto-discovered from the device and configured later via the **Options** flow (Settings → Devices & Services → 2N Intercom → **Configure**).

Example:

```
Connection
  Host: 192.0.2.20
  Username: homeassistant
  Password: ****
  → auto-detects HTTPS:443

Device
  Name: Front Door
  Camera: yes
  Doorbell: yes
  Ringing account: All calls
```

### 5. Verify in Home Assistant

After setup you should see:

- `camera.<name>_camera` — JPEG snapshots and a native MJPEG live view (no ffmpeg)
- `image.<name>_last_ring` — snapshot captured at the last ring, created when the camera is enabled; a failed capture keeps the previous image
- `image.<name>_last_access` — snapshot captured at the last granted access, including API access; requires an enabled camera but not event picture saving
- `event.<name>_doorbell` — one `ring` event per intercom-started ring, with the `button` attribute (call-button number) when the device reports it
- `event.<name>_access` — access-control activity and automation triggers when the intercom advertises access events, even with the doorbell disabled. See [Access event entity](README.md#access-event-entity) for an automation example and recorder privacy settings
- `binary_sensor.<name>_input_1` — real device input state
- Additional input and tamper binary sensors for the ports reported by the device, including extension modules (enabled by default)
- [Security entities](README.md#security-entities) — door alarms, fallback tamper sensor, silent alarm and login blocked, depending on the advertised events. Configure a door contact before enabling the door alarms.
- `binary_sensor.<name>_relay_1_active` — real cached relay state
- `sensor.<name>_sip_registration` — SIP registration diagnostic
- `sensor.<name>_call_state` — call state with `active_session_id` attribute
- `switch.<name>_<relay_name>` for door-type relays (auto-discovered)
- `cover.<name>_<relay_name>` for gate-type relays (after options flow override)
- Direct I/O output switches for physical outputs (disabled by default; see the safety warning below)
- `update.<name>_firmware` — installed/latest firmware and release notes, only when the device reports `firmwarePackage` (firmware 3.x)

Relays must be enabled in the **intercom settings** and selected under **Configure → Relays in Home Assistant** to appear (see [No relay entities appear](#no-relay-entities-appear)).

### 6. HomeKit (optional)

If you run the HA HomeKit Bridge, include only the camera in **Accessory** mode. HomeKit automatically links the doorbell event entity on the same device for video-doorbell behaviour and HomePod chimes. See [HOMEKIT_INTEGRATION.md](HOMEKIT_INTEGRATION.md) for UI setup and the optional explicit YAML link.

### 7. Using the entities

- **Camera** — open the camera card; the MJPEG live view starts directly without ffmpeg / HLS
- **Doorbell** — automate on a new timestamp of `event.<name>_doorbell` with `event_type: ring`, ignoring startup/restore and unavailable transitions (see [README automation examples](README.md#automation-examples)). The `sensor.<name>_call_state` entity carries the `active_session_id` attribute you'll need to terminate the same session
- **Door relay** — call `switch.turn_on` (the relay self-resets after the configured pulse duration)
- **Gate relay** — call `cover.open_cover` / `cover.close_cover`
- **Last-ring image** — use the image entity on a dashboard or in notifications to show who rang, rather than the current camera view
- **Event bus** — trigger automations on `2n_intercom_event` for rings, access-control events and security events (see [Event bus](#event-bus-2n_intercom_event))
- **Blueprint** — use the ready-made [doorbell notification blueprint](blueprints/doorbell_notification_answer_hangup.yaml) to send notifications with Answer, Hang Up, and an optional Unlock button for a relay on the same intercom. See the [setup and security notes](README.md#blueprint-doorbell-notification-with-answerhangup).

Upgrading to v1.5.0 removes the old doorbell binary sensor and its registry entry
automatically, without a deprecation period. Update existing automations,
blueprint inputs and explicit HomeKit links to the doorbell event entity.

## Reconfiguring or Re-authenticating

The integration supports the modern HA flows:

- **Reconfigure** (HA 2024.10+) — Settings → Devices & Services → 2N Intercom → ⋮ → **Reconfigure**. Update host, port, protocol, credentials, TLS verification, or the insecure Basic opt-in (plaintext HTTP or unverified HTTPS) without removing the entry. Automations stay attached.
- **Reauth** — when the device starts rejecting credentials the integration raises `ConfigEntryAuthFailed`, and HA shows a notification asking the user to re-enter the password. Click it to walk through the reauth flow.

For per-relay or device-feature changes, use the regular **Configure** (Options) button on the integration card.

Both the setup wizard and **Configure** only move forward. Intermediate steps show **Next**; the last step shows **Submit** and saves the draft. To change values from an earlier step, close the dialog and start again; closing discards unsaved changes. HTTP API credentials are changed only in **⋮ → Reconfigure**; the RTSP username/password in the camera options belong to a separate streaming account.

### Device options

Open **Configure** to choose device features, then camera settings (when enabled)
and one step per selected relay. In the **Device** step, **Relays in Home
Assistant** lists detected logical relays by number and saved name. All are
included by default, and newly enabled relays on the intercom appear
automatically. Deselecting a relay removes its switch or cover entity, so
automations, dashboards, and doorbell blueprint actions that use that entity
stop working for the relay. The relay still works on the intercom for cards,
codes, and calls; this setting does not change the intercom, physical IO
switches, or the relay-active diagnostic sensor.

Other Device-step options introduced in v1.5.0:

| Option | Default | Purpose |
|---|---|---|
| **Firmware channel** (`firmware_channel`) | Active track (`active_track`) | Check Active track, LTS (`lts`) or Beta (`beta`) firmware; never changes the device's AutoUpdate settings |
| **Default user for grant access** (`grant_access_user`) | Empty | Directory user for `2n_intercom.grant_access` when a service call omits `user`; clear the selection to require a user in every call |

Options added in v1.6.0, all off by default:

| Step | Option | Default | Purpose |
|---|---|---|---|
| Device | **Ring on call-button press** (`ring_on_keypress`) | Off | Also ring when a call button is pressed but starts no call (`KeyPressed`), for example a button with no call destination. Keypad keys never ring and the Called ID filter does not apply to button presses. Takes effect only when the device lists `KeyPressed` in `/api/log/caps` |
| Camera | **Save event pictures** (`save_event_pictures`) | Off | Save JPEGs from rings, card/code/mobile key/fingerprint attempts and granted API access to **Media → My media → 2n_intercom**, at most one every 10 seconds |
| Camera | **Keep pictures for (days)** (`event_picture_retention_days`) | *(none)* | Required before saving can be enabled: 1-365 days, older pictures are deleted automatically |

Saved pictures show people: every Home Assistant user with media access can see
them and Home Assistant backups include them. The local media folder must exist
and be writable, otherwise the form refuses to enable saving. See
[Event picture history](README.md#event-picture-history) for file names, the
10-second limit, retention cleanup and the last-ring image after a restart.

The grant-access selector shows directory names instead of UUIDs, including the
saved selection. If directory lookup fails, a warning is shown and the saved
user remains selectable. See the [HTTP API account privileges](README.md#http-api-account-privileges)
for **System - Control**, which directory queries require; this permission also
allows system configuration changes, so grant it only if acceptable.

The existing **Ringing account (peer)** (`called_id`) filter matches any peer in
the current session, including parallel/group calls. It ignores case, SIP/SIPS
scheme, host, port, SIP parameters and the suffix after `/`, so `1234567890/2`
matches `1234567890`. **All calls** matches all intercom-started rings, not calls
into the intercom from My2N, Control4 or a SIP phone. The same filter applies
when a button call connects without first reporting a ringing state.

Saved relay names, door/gate types and pulse durations are reused when you
select a relay again. If no relays are detected or the integration is not
loaded, the selector is not shown and existing exclusions are preserved.
See the [full options table](README.md#options-flow-parameters) for camera,
polling and per-relay settings.

## Restarting the intercom

To restart the device from Home Assistant, enable the **Restart** entity on the
intercom's device page. The entity is disabled by default and requires
**System - Control** on the intercom's HTTP API account. The intercom goes
offline during the restart; no integration reload is needed.

## Firmware availability

The **Firmware** update entity checks the public 2N update server at setup and
every **six hours**, independently of local polling. It shows installed/latest
versions and release notes, newest first. Select the channel in **Configure >
Device > Firmware channel**; use `homeassistant.update_entity` on the update
entity to refresh immediately. Failed checks keep the last known result.

Checks send only the firmware package, installed version and release-note
language, never device credentials. Devices without `firmwarePackage` do not get
this entity. **Install updates in the device web UI**, opened by the entity's
release link or the device page's configuration link. There is no Install button:
the integration never downloads, uploads, applies or triggers device firmware,
and never reads or changes the device's AutoUpdate settings.

## Physical I/O entities

Every input reported in both `/api/io/caps` and `/api/io/status` gets an
enabled-by-default binary sensor, including extension-module inputs. Ports named
`tamper` or ending in `.tamper` use the tamper device class. The existing built-in
`input1` sensor keeps its identity on upgrade. Input states follow `InputChanged`
events with polling as a safety net.

Every output reported by those endpoints, except the status LED `led_secured`,
gets a direct output switch. These switches are **disabled by default**; enable
only the ones you need in the entity settings. State follows `OutputChanged`
events with polling as a safety net. Control requires **I/O - Control** on the
HTTP API account.

**Safety warning:** direct output switches are **latching**, not timed pulses.
They bypass logical switch timing and can leave the door **unlocked until the
output is turned off**. They may coexist with a logical switch or gate cover
controlling the same relay. Prefer the logical switch/cover for normal timed
door or gate opening; direct outputs have no automatic turn-off timer.

## Services

| Service | Purpose |
|---|---|
| `2n_intercom.answer_call` | Answer the active call session (or a specific `session_id`) |
| `2n_intercom.hangup_call` | Hang up the active call session (or a specific `session_id`) with optional `reason` (`normal` / `rejected` / `busy`) |
| `2n_intercom.grant_access` | Open an access point on behalf of a directory user, applying their rights and logging access |

All services target a config entry; pass `data.config_entry_id` from YAML to select a specific intercom when more than one is loaded.

Recommended pattern: pair `hangup_call` with the call-state sensor's `active_session_id` attribute so an automation only ends the session it actually answered.

```yaml
- service: 2n_intercom.hangup_call
  data:
    config_entry_id: <entry_id>
    session_id: "{{ state_attr('sensor.front_door_call_state', 'active_session_id') }}"
    reason: normal
```

### Grant access and access-control events

`2n_intercom.grant_access` uses the device's access control, not direct relay
control. Pass `access_point: 0` for entry (default) or `1` for exit, and a
directory `user` UUID, or configure **Default user for grant access**. Only
Home Assistant administrators and calls without a Home Assistant user ID can
use a different directory user or supply one if there is no default. See
[Grant access vs. switch entities](README.md#grant-access-vs-switch-entities).
The access point must be enabled, the user must have access rights and the HTTP API account
needs **Access Control - Control** (separate from switch/cover permission).
Missing users and device denials raise errors; the service does not report a
denied access attempt as success.

```yaml
- service: 2n_intercom.grant_access
  data:
    config_entry_id: <entry_id>
    access_point: 0
    user: "01234567-89AB-CDEF-0123-456789ABCDEF"
```

The device records access under that user. Supported **access-control events**
(card, PIN, mobile key, fingerprint and granted/denied access) are also subscribed
through the log channel. Only events advertised by `/api/log/caps` are requested.
The latest event is included in diagnostics with user identities redacted; card
numbers, PIN codes and mobile-key IDs are never stored. Directory lookup resolves
user names when **System - Control** is granted. Enable **Logging** and the
feature-specific account privileges listed in the
[HTTP API account privileges table](README.md#http-api-account-privileges).

### Event bus: `2n_intercom_event`

Since v1.6.0 every accepted access-control event and every counted ring also
fires `2n_intercom_event` on the Home Assistant event bus. Listen in
**Developer tools → Events** or use an event trigger; the `type` field tells the
events apart (`ring`, `card_entered`, `code_entered`, `user_authenticated`,
`user_rejected`, …). Access events carry the credential type, access point,
direction, `granted` and, when known, `user_uuid` and `user_name`. PINs, card
numbers and mobile-key IDs are never included.

```yaml
trigger:
  - platform: event
    event_type: 2n_intercom_event
    event_data:
      type: code_entered
      granted: false
```

Home Assistant's recorder stores these events, including user names and UUIDs,
unless you add `2n_intercom_event` to `recorder.exclude.event_types`. The full
type list, payload table and more examples are in the
[README](README.md#event-bus-2n_intercom_event).

## Troubleshooting

### Integration not appearing
- Files must live in `config/custom_components/2n_intercom/`
- Restart HA, check logs for import errors

### Setup fails with "Cannot Connect"
- Verify host/port and enable HTTPS on the device. Setup tries verified HTTPS first, unverified HTTPS for self-signed certificates second, and plaintext HTTP last. Existing entries keep their saved protocol until reconfigured.
- The 2N HTTP API exposes a **per-service-group** auth setting in the device web UI under **Services → HTTP API**. Each service group (Camera, Switch, I/O, Phone, Call, Log) can be set to None, Basic, or Digest independently. The integration handles whatever combination the operator has chosen, but the configured username/password must be valid for **every** group it talks to

### Basic authentication blocked / upgrading existing installations

Basic fallback is automatic only over **HTTPS with certificate verification enabled**. Plaintext HTTP and HTTPS with an unverified certificate both require explicit consent. Digest works without this opt-in, including with the factory self-signed certificate.

For initial setup, a dedicated error tells you to switch the device's **Services → HTTP API** service groups to **Digest**, or install a certificate Home Assistant trusts. There is deliberately no **Allow insecure connection** field in initial setup.

**Breaking security change:** after upgrading, an existing Basic entry using unverified HTTPS no longer connects unless it already has the opt-in. A log warning, a Repair issue and a dedicated reauth error point to the remedies. Prefer Digest, or install a trusted certificate and enable TLS verification in **Reconfigure**. If you explicitly accept the risk of exposing the API password, use **Settings → Devices & Services → 2N Intercom → ⋮ → Reconfigure → Allow insecure connection**. The Repair issue clears after a successful update or entry unload.

### Reauth notification keeps reappearing
- A Digest challenge that succeeds on retry does not trigger reauth. Home Assistant asks for credentials again after three consecutive polling updates fail authentication.
- Credentials really are wrong, or the account is locked on the device. Clear it via the 2N web UI, then complete the reauth flow
- If a service requires Basic auth over HTTP or unverified HTTPS, configure Digest on the device or use HTTPS with a trusted certificate and verification enabled. The explicit insecure opt-in is in **Reconfigure**, as described above.

### Camera entity exists but has no live view
- Open the entity attributes — `live_view_selected_mode` should be `mjpeg` (or `rtsp`), and `mjpeg_available` should be `true`
- If the device's RTSP licence isn't enabled, MJPEG is the only path. The integration prefers MJPEG automatically when RTSP is unreachable
- Reload the integration after changing camera caps on the device

JPEG snapshots use the smallest size in `camera/caps` covering both requested
dimensions, or the largest supported size if none covers them. This avoids
repeated rejected resolutions and 640x480 retries for arbitrary dashboard sizes.

### Doorbell event not firing
- Ring detection is exclusively event-driven via `/api/log/subscribe` — there is no polling fallback. On reconnect, the listener requests up to 30 seconds of history if the device supports it. Repeated failures are retried with exponential backoff
- Check the integration log for a warning after a minute without a successful pull, followed by an info message when the channel recovers
- Unexpected log listener errors are reported without event details. A warning about event processing or state publication does not mean the listener has stopped.

### No relay entities appear

Only relays enabled in the **intercom settings** are reported by `/api/switch/caps`. Enable the relay (switch) in the intercom's web interface and reload the integration from **Settings → Devices & Services → 2N Intercom → ⋮ → Reload** if needed. Also make sure the relay is selected in **Configure → Relays in Home Assistant**. The integration cannot enable relays on the device.

### Relay not actuating
- Verify the relay number matches the physical hardware (1-4)
- Test the same `switch/ctrl` call from `curl` against the device
- The relay-active binary sensor reflects real device state — if it doesn't toggle, the device itself isn't switching
- On Control4 DS2 / DS2 Mini units the lock or gate may be wired to Control4 hardware instead of the 2N relay; then the 2N relay can switch while nothing physical happens. See [README → Known Limitations](README.md#known-limitations)

## Multiple instances

Add the integration multiple times to drive several intercoms — each entry has its own coordinator, services target, and entities.

## Development Status

Implemented:

- Connection / device config flow + reauth + reconfigure + options flow
- Native MJPEG live view (no ffmpeg) and RTSP fallback
- Event-driven state updates (ring, switch, IO, phone, config) with backup polling safety net
- Diagnostic sensors (SIP registration, call state)
- Real cached relay/input state
- `answer_call` / `hangup_call` services
- Auto-discovered switch / cover entities for relays
- HomeKit bridge mapping
- Full HA 2026.4+ compliance
- SSDP / mDNS discovery with verified address updates
- Doorbell event entity with HomeKit camera auto-linking and last-ring image
- Extension-module input/tamper sensors and disabled-by-default direct output switches
- `grant_access` service, directory-user option and supported access-control events
- Informational firmware update entity with Active track / LTS / Beta channel option
- `2n_intercom_event` bus events for rings and access-control events with person attribution
- Opt-in event picture history in the media browser with mandatory retention
- Call-button number on the doorbell event and opt-in ring on call-button press

Downstream HA automations (mobile actionable notifications, KNX door opening, etc.) consume the entities and services above; they're not part of the fork itself.

## Support

Open an issue on the [GitHub repository](https://github.com/mastalir1980/ha-2N-intercom/issues).
