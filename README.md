# ha-2N-intercom

Home Assistant custom integration for 2N IP Intercom systems with camera, doorbell, relay, call control, and HomeKit support.

## Supported Devices

| Device | Firmware | Status | Notes |
|---|---|---|---|
| **2N IP Verso** | 2.50.0.76.2 | **Verified** | Tested with and without RTSP license. Primary development target. |
| **2N IP Verso 2.0** | 2.50.x | **Expected to work** | Same API as Verso; untested in this fork |
| **2N IP Solo** | 2.50.x | **Expected to work** | Single-button variant; same HTTP API family |
| **2N IP Base** | 2.50.x | **Expected to work** | Same HTTP API family |
| **2N IP Style** | 2.50.x | **Expected to work** | Same HTTP API family |
| **2N IP Force** | 2.50.x | **Expected to work** | Same HTTP API family |
| **2N IP Safety** | 2.50.x | **Untested** | Same API but may lack camera |
| **2N IP Audio** | 2.50.x | **Untested** | No camera module |
| **Control4 DS2 Door Station** | 2.43.1.56.3 | **Community-reported** | Rebranded 2N IP Verso. Credentials are set by the Control4 installer, see [Control4 door stations](#control4-door-stations-rebranded-2n) |
| **Control4 DS2 Mini Door Station** | 2.43.1.56.3 | **Community-reported** | Rebranded 2N IP Solo. Same as the DS2 |
| **Control4 DS3 Door Station** | — | **Untested** | Likely a rebranded 2N IP Verso 2.0 (same 138°×105° field of view and H.264/H.265/MJPEG codecs). Setup is expected to match the [DS2](#control4-door-stations-rebranded-2n), but nobody has tested one with this integration yet |
| Older 2N devices | < 2.40 | **Not supported** | Different API surface |
| Non-2N intercoms | — | **Not supported** | 2N HTTP API only |

"Expected to work" means the device uses the same `/api/` HTTP API family as the verified target and should function correctly, but has not been tested by the maintainers. If you run one of these devices and can confirm or deny, please open an issue.

## Features

### Camera
- **JPEG snapshot** via `/api/camera/snapshot`
- Snapshot sizes are selected from `camera/caps`: the smallest supported size covering both requested dimensions, or the largest available. Unsupported dashboard sizes no longer cause a rejected request and a 640x480 retry on every refresh
- **Native MJPEG live view** via `/api/camera/snapshot?...&fps=<n>` — served through Home Assistant's `MjpegCamera`, no ffmpeg/HLS round-trip
- **RTSP stream source** when the device exposes it — requires separate RTSP credentials configured in the options flow (the 2N RTSP server has its own user database independent of the HTTP API accounts)
- **HTTP API credentials stay in the integration's authenticated request path** — they are not passed to `MjpegCamera` or embedded in HTTP camera URLs exposed to logs, diagnostics, or dashboards
- **Last-ring image** (`image.<intercom>_last_ring`) — a JPEG captured from the configured camera source the moment the doorbell rings, so you can see who rang even after they left. A failed capture keeps the previous image. Created only when the camera is enabled. After a restart, the newest saved ring picture is restored when event picture saving is opted into; otherwise the image starts empty
- **Last-access image** (`image.<intercom>_last_access`) — a snapshot of the last granted access by card, keypad code, mobile key, fingerprint or API. Like Last ring, it requires an enabled camera, not **Save event pictures**. Denials and failed captures leave the image unchanged
- HomeKit-compatible video doorbell

### Doorbell and call lifecycle
- **Event-driven ring detection** via `/api/log/subscribe` + `/api/log/pull` background loop with automatic re-subscribe and exponential backoff
- Only calls started by the intercom trigger the doorbell (for example, a visitor button press); calls into the intercom from My2N, Control4, or a SIP phone do not
- If a button call is answered before it reaches a ringing state, the doorbell fires when the call connects. The ringing-account filter still applies
- **Event-driven state updates** for switches, IO, SIP registration, and device config changes via the same subscription channel
- **Doorbell event** (`event.<intercom>_doorbell`, device class `doorbell`) is the only doorbell entity. It emits one `ring` per intercom-started ring, with `button` (the integer call-button number), called peer and caller name/number when known. The button number is read from the intercom event; only button 1 has been verified on real hardware. Older firmware may not send it, so an unknown `button` is omitted without changing ring detection. HomeKit automatically links it to the camera on the same device
- **`2n_intercom.answer_call`** and **`2n_intercom.hangup_call`** services that target a config entry and (optionally) a specific session id, with `reason` selector (`normal`/`rejected`/`busy`)
- Diagnostic sensors: SIP registration status, call state with `active_session_id` attribute

### Access control
- **`2n_intercom.grant_access`** service — opens an access point through the device's access control on behalf of a directory user (see [Services](#services))
- **Access-control events** (card, PIN code, mobile key, fingerprint, authenticated/rejected user, access taken/blocked/limited, API access) are subscribed via the log channel — only those the device lists in `/api/log/caps`. The latest event (type, credential, access point, granted/denied, user name resolved from the directory) is kept by the coordinator and shown in diagnostics. Card numbers, PIN codes and mobile-key ids are never stored
- **Access event entity** (`event.<intercom>_access`) — shows access events in the device history and can be selected in the automation editor, even with the doorbell disabled. It appears only when `/api/log/caps` lists at least one access event. See the [Access event automation](#access-event-entity)
- **Automation event bus** — every accepted access or security event and every counted ring fires `2n_intercom_event`, with person attribution when known (see [Event bus](#event-bus-2n_intercom_event))

### Door / Gate / Relay control
- **Switch** entities for door relays (momentary)
- **Cover** entities for gate relays (garage-door style)
- Relays auto-discovered from `/api/switch/caps` — configurable pulse duration and per-relay name via options flow
- The device only reports relays enabled in the **intercom settings**. If a relay entity is missing, check that the relay is enabled on the intercom and selected under **Configure → Relays in Home Assistant**. The integration cannot enable relays on the device.
- Relay/input states are read from the device (`switch/status`, `io/status`), not optimistic
- HomeKit accessory mapping per relay type

### Configuration
- UI-driven two-step setup (connection → device). Auto-detection tries verified HTTPS:443, then unverified HTTPS for self-signed certificates, and finally HTTP:80 with a warning
- **Reauth flow** — when credentials are rejected the integration raises `ConfigEntryAuthFailed`, so HA opens a notification asking the user to re-enter credentials instead of looping on `ConfigEntryNotReady`
- **Reconfigure flow** — change host/port/protocol/credentials/SSL without removing the entry (HA 2024.10+)
- **Options flow** — device features, polling interval, camera transport, and per-relay overrides (name, type, pulse duration). Relays are auto-detected from the device
- Optional "Ringing account (peer)" filter for multi-button setups: matches any peer called in the current session, including parallel/group calls (`All calls` matches every button). Peer comparison ignores case, SIP/SIPS scheme, host, port and SIP parameters

### Restart button

Every intercom has a **Restart** button (`button.<intercom>_restart`) that is
**disabled by default**. To use it, enable the entity in Home Assistant and
grant the intercom's HTTP API account **System - Control**. Pressing it restarts
the intercom, not Home Assistant. The device goes offline briefly; the
integration reconnects automatically when it comes back.

### Firmware updates

The **Firmware** update entity shows the installed and latest firmware versions
and release notes, newest version first. It is created only when `/api/system/info`
reports `firmwarePackage` (available on firmware 3.x).

Choose **Firmware channel** (`firmware_channel`) in Configure's Device step:
**Active track** (`active_track`, the default), **LTS** (`lts`), or **Beta** (`beta`).
This is an integration preference; the intercom's own AutoUpdate settings are
never read or changed.

Home Assistant checks the public 2N update server at setup and every **six hours**,
independently of local status polling. You can also call
`homeassistant.update_entity` on the firmware entity to check immediately.
The request sends only the firmware package, installed version and release-note
language (`en`); it never sends device credentials. A failed check keeps the last
known result, not an incorrect "up to date" state.

**Updating happens in the device web UI.** The entity's release link and the
device page's configuration link open that interface. There is no Install button;
the integration does not download, upload, apply or trigger device firmware.

**OEM-branded units get no firmware entity.** The Control4 DS2 Door Station (verified on firmware `2.43.1.56.3`) reports an empty `firmwarePackage`, so there is nothing to look up on the 2N update server and the entity is not created. The device's own web UI check (**Maintenance → System → Check Now**) can't check either and shows "Server error". Firmware for these units comes from the OEM, for example through the Control4 controller or your dealer.

## Capability Matrix

| Category | Status | Notes |
|---|---|---|
| **Done** | JPEG snapshot, native MJPEG live view, RTSP stream source (when licensed), event-driven ring/switch/IO/phone/config state, backup polling safety net, relay switch/cover control with real device state, SIP/call diagnostic sensors, answer/hangup/grant_access services, access-control events, last-ring image, reauth and reconfigure flows, HomeKit bridge mapping | All verified against 2N IP Verso 2.50.0.76.2 |
| **Out of fork scope** | Two-way audio, multi-tenant directory UX, keypad workflow, lift control, mass-notify | Not needed for a single-family-house deployment |
| **License-dependent** | Automation API, Audio Test, NFC, Noise Detection, SMTP, FTP, SNMP, TR069, Lift Control | Only available when the device license exposes them; not planned in this fork |

### Camera Support Baseline

Verified on a 2N IP Verso with firmware `2.50.0.76.2`:

- RTSP server license: `NO`
- JPEG snapshot works without `fps`
- MJPEG works via `/api/camera/snapshot?...&fps=<n>` over both HTTP and HTTPS
- Valid `fps` values are **`1..15`** (`fps >= 16` returns API error code `12`)
- Resolutions are taken from `camera/caps`. Observed values include
  `176x144`, `320x240`, `352x288`, `640x480`, `800x600`, `1280x960`, `160x120`, `352x272`, `480x272`, `1024x600`, `1280x720`, `640x360`

Helper: [`api.validate_mjpeg_fps`](custom_components/2n_intercom/api.py).

### Authentication

The 2N HTTP API exposes a **per-service-group** authentication setting in the device web UI under **Services → HTTP API**. Each service group (Camera, Switch, I/O, Phone, Call, Log, …) can be set to **None / Basic / Digest** independently, so a single account can end up answering some endpoint families with Basic and others with Digest depending on how the operator has configured the device.

The integration negotiates authentication per request, subject to transport security:

- The HTTP client uses `aiohttp`'s `DigestAuthMiddleware` (with `preemptive=False`) so it answers Digest challenges automatically.
- When the device answers a request with `401 + WWW-Authenticate: Basic`, the client retries with Basic auth only over **HTTPS with certificate verification enabled**. Plaintext HTTP and HTTPS with an unverified certificate both require **Allow insecure connection** (`allow_insecure`, default off) in **Reconfigure**. Digest authentication remains supported over all these transports without the opt-in.

Prefer HTTPS with certificate verification. Factory self-signed certificates use encrypted HTTPS without identity verification: an impersonating server could obtain the Basic password. Switch the device's **Services → HTTP API** service groups to **Digest**, or install a certificate Home Assistant trusts. Initial setup deliberately has no insecure opt-in; a blocked Basic challenge shows a dedicated error explaining these device-side fixes.

**Upgrade notice (breaking security change):** existing entries using Basic with an unverified HTTPS certificate stop connecting, just like HTTP Basic entries without the opt-in. Saved connection settings are not changed automatically. A log warning, a Repair issue and the reauth error explain the fix: use Digest, or install a trusted certificate and enable certificate verification in **Reconfigure**. Only if you accept the risk of exposing the API password, open **Settings → Devices & services → 2N Intercom → ⋮ → Reconfigure → Allow insecure connection**. The Repair issue clears after a successful update or entry unload.

If the device returns another Digest challenge after the middleware's retry, the
integration tries once more with a fresh challenge before counting an authentication
failure. The event listener uses its own Digest session, separate from polling and
camera requests. After an authentication failure, session recovery preserves Home
Assistant's shared HTTP connector. Three consecutive polling updates that fail
authentication trigger reauth; a successful update resets the counter. During
startup, those retries happen within the same setup attempt so an invalid stored
password still triggers reauth instead of leaving the integration in an endless
setup-retry loop.

The same username and password must work for every service group the integration touches. **Don't try to "simplify" `_async_request`** by hard-coding one scheme — the dual-auth path exists exactly because the device exposes the choice per service group.

#### Control4 door stations (rebranded 2N)

Some Control4 door stations are rebranded 2N intercoms:

- **DS2 Door Station**: a rebranded 2N IP Verso (first generation)
- **DS2 Mini Door Station**: a rebranded 2N IP Solo
- **DS3 Door Station**: likely a rebranded 2N IP Verso 2.0 (untested). Its camera module also fits a DS2 chassis as an upgrade

They use the same `/api/` HTTP API and the same 2N web UI as 2N's own units. The difference is that the Control4 installer sets up the accounts (web UI admin and HTTP API user) during installation, and owners usually know neither password.

To get the HTTP API credentials:

- Ask your Control4 dealer for the door station's HTTP API username and password, or
- If you have access to **Composer Pro**: select the door station's driver, open its **Properties** tab and expand **Advanced**. The HTTP API username and password are shown there.

Once you can log in to the 2N web UI, the account is visible and manageable there like on any 2N device (**Services → HTTP API → Account**). Use those credentials, together with the door station's IP address, in the setup flow.

On Control4 installs some physical I/O (call button, relay outputs) may be wired into Control4's own hardware instead of being driven by the 2N board. See [Known Limitations](#known-limitations).

#### RTSP authentication

The 2N RTSP server has its **own user database**, completely independent of the HTTP API accounts. RTSP credentials are configured on the device under **Services → Streaming → RTSP Server → User Database**. There is no fallback from HTTP API credentials to RTSP credentials — they are separate systems.

The integration provides optional **RTSP username** and **RTSP password** fields in the camera options step (distinct from the HTTP API credentials, which live in setup / ⋮ → Reconfigure). The password field is masked and the stored password is never shown when the dialog is reopened — leave it empty to keep the stored password, or clear the username to remove the RTSP credential pair completely. When configured:

- The RTSP probe performs a full Digest authentication handshake (unauthenticated OPTIONS → 401 challenge → authenticated OPTIONS) to validate that the credentials actually work before marking RTSP as available.
- RTSP URLs embed the credentials for the HA stream worker (`rtsp://user:pass@host:554/h264_stream`). Special characters in credentials are URL-encoded.
- Without RTSP credentials, the integration will not attempt RTSP even if the device has a valid RTSP license — it falls back to MJPEG.

## Architecture

- **DataUpdateCoordinator** centralises polling, caching, and the background log listener
- **MJPEG-first camera** built on `homeassistant.components.mjpeg.MjpegCamera`
- **Event-driven + backup polling** — real-time state via log subscriptions; low-frequency polling (default 60 s) as a safety net
- **`TwoNIntercomEntity`** base class shared by all platforms — single source for `device_info`, `available`, and `_attr_has_entity_name`
- Platform-based: `camera`, `image`, `event`, `binary_sensor`, `switch`, `cover`, `sensor`, `update`

## Manual

- Install and setup: [INSTALLATION.md](INSTALLATION.md)
- HomeKit details: [HOMEKIT_INTEGRATION.md](HOMEKIT_INTEGRATION.md)
- Implementation overview: [IMPLEMENTATION_SUMMARY.md](IMPLEMENTATION_SUMMARY.md)
- Release notes: [CHANGELOG.md](CHANGELOG.md)

## Installation

<!-- ha-marketplace:exclude-start -->

Marketplace and HACS both include [mastalir1980/ha-2N-intercom](https://github.com/mastalir1980/ha-2N-intercom) in their default list.

### Marketplace (Home Assistant 2026.11+)

1. In Home Assistant, go to **Settings → Marketplace**.
2. Search for **2N Intercom** and open its listing.
3. Click **Install** and restart Home Assistant when prompted.

### HACS (Home Assistant before 2026.11)

1. Open **HACS** from the Home Assistant sidebar.
2. Search for **2N Intercom** and open its listing.
3. Click **Download** and restart Home Assistant.

### Manual installation

1. Copy `custom_components/2n_intercom` into your HA `config/custom_components/`
2. Restart Home Assistant
3. Settings → Devices & Services → **+ Add Integration** → 2N Intercom

<!-- ha-marketplace:exclude-end -->

### Removing the integration

1. Settings → Devices & Services → 2N Intercom
2. Click the three-dot menu (⋮) on the integration card → **Delete**
3. Confirm the removal

All entities, devices, and automation references created by this integration are removed immediately. No restart is required. If you installed via HACS, you can also uninstall the repository entry from HACS → Integrations afterwards to stop receiving update notifications.

### Reconfiguring or re-authenticating

- **Reconfigure**: Settings → Devices & Services → 2N Intercom → ⋮ → **Reconfigure**. Lets you change host/port/protocol/credentials without removing the entry.
- **Reauth**: triggered automatically when the device starts rejecting credentials. HA shows a notification — click it to re-enter the password.

### Doorbell migration in v1.5.0 (breaking change)

The doorbell binary sensor is removed without a deprecation period. Its old
registry entry is removed automatically when the integration loads. Update
automations and blueprint inputs to use `event.<intercom>_doorbell`, and change
explicit HomeKit `linked_doorbell_sensor` references to that event entity.
Automations must react to a new event timestamp with `event_type: ring`, not an
`on` state; ignore startup, restore and unavailable transitions (see the example
below). Ring detection, Called ID filtering and the last-ring image are unchanged.

## Configuration

### Automatic discovery

Devices appear under **Settings > Devices & services > Discovered** using SSDP
on older firmware (including Control4 DS2 / DS2 Mini units) and mDNS (Zeroconf)
on 2N OS 4.0, which no longer offers SSDP. Home Assistant must receive multicast
from the device's network. mDNS discovery matches only devices with the MAC
prefix `7C:1E:B3`; use manual setup if your device has a different prefix.
Start setup from **Discovered** to prefill the host and use the announced name
as the default display name. You still need the intercom's HTTP API credentials.

Once configured, the entry follows the device when its IP address changes.
The integration matches the announcement against a separately stored MAC address,
then confirms the device identity at the new address with the stored API
credentials and TLS settings before updating the host and reloading the entry.
The API-reported MAC must match, as must the serial number for a serial-based
unique ID. Failed verification leaves the entry unchanged and logs one WARNING
per candidate host per entry lifetime. An INFO log records successful moves.
Existing entries learn their MAC address from the device on their next setup;
their unique ID remains unchanged.

Discovery verification never sends HTTP Basic credentials over HTTP or
unverified HTTPS, even with **Allow insecure connection** enabled. Such devices
must support Digest authentication for automatic address updates. Use HTTPS,
preferably with certificate verification enabled through **Reconfigure**, and
keep untrusted devices off the intercom's network. Manual setup and Reconfigure
remain available if discovery or identity verification cannot complete.

### HTTP API account privileges

Configure the integration's HTTP API account under **Services > HTTP API > Accounts**
on the intercom. Grant the privileges for the features you use:

| Privilege (group - Monitoring/Control) | Features that need it |
|---|---|
| **System - Monitoring** | Device information and capability discovery (`/api/system/info`, `/api/system/caps`) |
| **System - Control** | Directory lookup (`/api/dir/query`): called-ID peers, the grant-access user list, and user names for access events; the optional Restart button (`/api/system/restart`) |
| **Switches - Monitoring** | Logical relay discovery and state for switch/cover entities (`/api/switch/caps`, `/api/switch/status`) |
| **Switches - Control** | Door/gate relay commands from switch/cover entities (`/api/switch/ctrl`) |
| **I/O - Monitoring** | Physical input/output discovery and state, including module and tamper ports (`/api/io/caps`, `/api/io/status`) |
| **I/O - Control** | Direct latching output switches (`/api/io/ctrl`) |
| **Phone/Calls - Monitoring** | SIP registration and call state (`/api/phone/status`, `/api/call/status`) |
| **Phone/Calls - Control** | The `answer_call` and `hangup_call` services (`/api/call/answer`, `/api/call/hangup`) |
| **Camera - Monitoring** | Camera capabilities, JPEG snapshots, MJPEG live view, and the last-ring image (`/api/camera/caps`, `/api/camera/snapshot`) |
| **Access Control - Control** (API Access Control service group) | The `grant_access` service (`/api/accesspoint/grantaccess`); separate from relay switch/cover control |

Enable the **Logging** service for the event stream (`/api/log/*`). Events are
filtered by the account's per-event monitoring privileges; see the
[2N log subscription documentation](https://wiki.2n.com/hip/hapi/latest/en/5-prehled-funkci-http-api/5-10-api-log/5-10-2-api-log-subscribe)
for the event-specific requirements. The endpoint privileges above follow the
[2N HTTP API function overview](https://wiki.2n.com/hip/hapi/latest/en/5-prehled-funkci-http-api);
the integration's endpoint usage is listed in [API Reference](docs/API_REFERENCE.md).

**Without System - Control**, the integration still works with the other required
privileges, but directory-backed features degrade: called-ID peers and grant-access
users cannot be loaded from the directory, and access-event names cannot be
resolved through it. The options flow's **Device** step shows the translated
`directory_unavailable` error without blocking the form; an already saved
grant-access user UUID remains selectable.

**System - Control also permits system configuration changes**, not just directory
reads. Only grant it if you accept that broader permission; the integration uses
it to read the directory and restart the intercom on demand, not to change system
configuration.

### Initial setup

The setup wizard has two steps:

1. **Connection** — host, username, password. Protocol (HTTPS/HTTP) and port (443/80) are auto-detected
2. **Device** — display name, enable camera, enable doorbell, optional ringing account (peer)

The wizard only moves forward. To change values from an earlier step, close the dialog and start again. Nothing is saved until you submit the Device step.

Relays are **not** configured during initial setup. The integration auto-discovers enabled relays from the device's `/api/switch/caps` endpoint and creates switch entities automatically. To override relay names, types (door/gate), or pulse durations, open the **Options** flow after setup.

Relays must first be enabled in the **intercom settings**; the integration cannot enable them, so if none appear, enable them there and reload the integration (see [Door / Gate / Relay control](#door--gate--relay-control)).

### Initial setup parameters

| Step | Parameter | Type | Default | Description |
|---|---|---|---|---|
| Connection | `host` | string | *(required)* | IP address or hostname of the intercom |
| Connection | `username` | string | *(required)* | Device API username |
| Connection | `password` | string | *(required)* | Device API password |
| Device | `name` | string | *(auto-detected)* | Display name in Home Assistant |
| Device | `enable_camera` | bool | `true` | Create the camera and last-ring image entities |
| Device | `enable_doorbell` | bool | `true` | Create the doorbell event entity |
| Device | `called_id` | string | `All calls` | Ringing account / peer filter |

### Options flow parameters

After initial setup, open the integration's **Options** (Settings → Devices & Services → 2N Intercom → **Configure**) to change behavioral settings without removing the entry. The IP address, port and HTTP API credentials are **not** part of Configure — change them via **⋮ → Reconfigure** on the integration card (or the reauth prompt when credentials stop working).

The options flow has three kinds of steps:

1. **Device** — name, feature toggles, relay selection, backup polling interval, firmware channel, ringing account, default grant-access user
2. **Camera** *(only when camera is enabled and the device has a camera)* — live view mode, RTSP credentials, MJPEG resolution/fps, camera source, event picture saving and retention
3. **Relay** *(one per selected relay)* — name, device type (door/gate), pulse duration

Intermediate steps show **Next**; the last step shows **Submit**. The flow only moves forward: to change values from an earlier step, close the dialog and start again. Values entered in this session — camera settings and each relay's override — stay in the draft and are saved only when you submit the last step. Closing the dialog discards the draft.

**Relays in Home Assistant** lists the detected logical relays by number and saved name. Deselecting a relay removes its switch or cover entity from Home Assistant. Any automations, dashboards, or doorbell blueprint actions that use the removed entity stop working for that relay. Nothing changes on the intercom: the relay still works for cards, codes, and calls. Physical IO switches and the relay-active diagnostic sensor are unaffected.

Saved relay names, door/gate types, and pulse durations are preserved for relays not shown in the flow and are reused when a relay is selected again. Only exclusions are saved (`hidden_relays`), so newly enabled relays appear automatically. If no relays are detected or the entry is not loaded, the field is not shown and existing exclusions are preserved.

| Step | Parameter | Type | Default | Description |
|---|---|---|---|---|
| Device | `name` | string | *(from setup)* | Display name |
| Device | `enable_camera` | bool | `true` | Toggle camera and last-ring image entities |
| Device | `enable_doorbell` | bool | `true` | Toggle doorbell event entity |
| Device | **Relays in Home Assistant** | multi-select | All detected relays | Choose which logical relays get a switch or cover entity |
| Device | `ring_on_keypress` | bool | `false` | Also ring on a call-button press that starts no call (`KeyPressed`). See below |
| Device | `scan_interval` | 2-600 (s) | 60 | Backup polling interval. Events deliver real-time updates; polling only runs as a safety net |
| Device | `firmware_channel` | `active_track` \| `lts` \| `beta` | `active_track` | Firmware availability channel; maps to the public update server's `newest` / `lts` / `early` tracks. Does not change device AutoUpdate settings |
| Device | `called_id` | string | `All calls` | Ringing account / peer filter |
| Device | `grant_access_user` | directory user (UUID) | *(empty)* | Default user for `2n_intercom.grant_access` when the call does not pass `user`. Picked from the device directory; clear the selection to remove the default |
| Camera | `live_view_mode` | `auto` \| `rtsp` \| `mjpeg` \| `jpeg_only` | `auto` | Camera live view transport. `auto` picks RTSP if licensed and RTSP credentials are set, then MJPEG, then snapshots |
| Camera | `rtsp_username` | string | *(empty)* | Optional. RTSP server username — created on the intercom under Services → Streaming → RTSP Server → User Database; the HTTP API account does **not** work here. Empty = RTSP is never tried, MJPEG is used |
| Camera | `rtsp_password` | string | *(empty)* | Optional. RTSP server password (masked field, never shown when the dialog is reopened — leave empty to keep the stored password; clear the username to remove the credential pair) |
| Camera | `camera_source` | `internal` \| `external` | `internal` | Which camera sensor to stream (external = secondary module) |
| Camera | `mjpeg_width` | 160-2592 (px) | 1280 | MJPEG stream width |
| Camera | `mjpeg_height` | 160-2592 (px) | 960 | MJPEG stream height |
| Camera | `mjpeg_fps` | 1-15 | 10 | MJPEG frame rate. Lower values reduce bandwidth |
| Camera | `save_event_pictures` | bool | `false` | Opt into saving ring and access pictures in HA's local media folder. See [Event picture history](#event-picture-history) for privacy and storage requirements |
| Camera | `event_picture_retention_days` | int (days), 1-365 | *(no default)* | Mandatory when saving is enabled; choose how many days pictures are kept |
| Relay | `relay_name` | string | `Relay N` | Display name for this relay |
| Relay | `relay_device_type` | `door` \| `gate` | `door` | Door → switch entity, Gate → cover entity |
| Relay | `relay_pulse_duration` | int (ms) | *(from device)* | How long the relay stays triggered. Default is the device's switchOnDuration |

For Called ID (`called_id`), the part after `/` is ignored when matching peers, so `1234567890/2` matches `1234567890`.

**Ring on call-button press** (`ring_on_keypress`, off by default): a call button with no call destination only reports `KeyPressed` and never starts a call, so without this option it never rings. With it on, a press of a call button (reported as `%1`, `%2`, …) rings the doorbell once, also when the press starts a call. Keypad keys (digits, `*`, `#`) never ring, so entering a PIN does not ring. Called ID (`called_id`) does not apply to button presses, because a press has no peer: with a specific Called ID, every call-button press rings. The option only takes effect when the device lists `KeyPressed` in `/api/log/caps`. A ring from a button press carries `button` (for example, `%2` gives the integer `2`) but no `called_peer` attribute. When a press also places a call, the ring can fire on the press before the call is known, so that ring has no `called_peer` either; leave the option off if your automations rely on it. The first event that counts the ring determines its button; later events of the same press do not change it.

The default grant-access user is displayed by directory name, even when the stored UUID uses different letter case. Unnamed directory entries and unknown stored users have explicit localized labels. If the directory cannot be loaded, the form shows a warning; the stored user remains selected and you can still submit the options without changing it.

### Event picture history

**Save event pictures** is off by default and requires an enabled camera on a device that has one. Opt in on the **Camera** options step and choose **Keep pictures for (days)** (`event_picture_retention_days`, integer 1-365). Retention has **no default** and must be entered before saving can be enabled.

Pictures appear in **Media → My media → 2n_intercom** as JPEG files:

```text
<media dir>/2n_intercom/<slugified entry title>/<YYYY-MM-DD>/<HHMMSS>-<kind>.jpg
```

Dates and times use Home Assistant's local time. The entry title is converted to a safe folder name. The kinds are `ring`, `access-granted` and `access-denied`: rings and card, keypad-code, mobile-key or fingerprint access attempts use the configured camera source. Granted API access (including `2n_intercom.grant_access`) is also captured and saved as `access-granted`; denied API attempts are not photographed. Filenames do not contain credential or user identifiers.

The media root is `hass.config.media_dirs["local"]`, or the only configured media directory if there is exactly one and no `local` entry. It must already exist and be writable; an unavailable media root prevents enabling saving. A media root whose path contains a symbolic link (the folder itself or any parent folder) is treated as unavailable. With several directories and no `local` entry, no root is selected.

At most one picture is saved per entry every **10 seconds**, across all three kinds. Rings and granted access within this window still update their respective image entities in memory, even though no additional file is saved. Retention cleanup runs at setup and every **24 hours**, deleting expired pictures and then empty date folders **only inside this entry's own folder**.

After a restart with saving on, Last ring restores the newest saved `ring` picture and Last access restores the newest saved `access-granted` picture. With saving off, both start empty. Renaming the integration entry creates a new folder: the old folder is no longer cleaned automatically and must be deleted manually.

**Privacy:** these pictures show people, including when a door was opened remotely. With the camera enabled, people with access to the image entity can see the latest granted-access snapshot even with saving off. Opting in stores a history on the Home Assistant disk, where **every Home Assistant user with media access can see it**, and **Home Assistant backups include it**. Choose a retention period appropriate for your household and account for copies in backups or on phones that receive notifications.

#### Notify with the last-access picture

The Last access entity's `credential_type` is `card`, `code`, `mobile_key`, `fingerprint` or `api`. It is `null` on a restored picture because history does not store the credential type. The `media_content_id` attribute is the `media-source://` ID for the displayed picture when it was saved, or `null` otherwise. Neither attribute contains user names or credential values. A saved link stops working when retention removes the file.

Use the image entity as the trigger, not `2n_intercom_event`: the event fires immediately, before the picture is ready, and its payload has no picture link. This Companion App example sends a notification only when the picture was saved. The `unavailable` check prevents a false notification with the old picture when the connection to the intercom recovers. Replace the entity and notification service with yours.

```yaml
automation:
  - alias: Notify when access is granted with a saved picture
    triggers:
      - trigger: state
        entity_id: image.home_intercom_last_access
        to: null  # Ignore attribute-only changes
    conditions:
      - condition: template
        value_template: >-
          {{ trigger.from_state is not none
             and trigger.from_state.state != 'unavailable'
             and trigger.to_state is not none
             and trigger.to_state.attributes.get('media_content_id') is not none
             and trigger.to_state.attributes.get('credential_type') is not none }}
    actions:
      - action: notify.mobile_app_your_phone
        data:
          message: "Access granted ({{ trigger.to_state.attributes.credential_type }})"
          data:
            image: >-
              {{ trigger.to_state.attributes.media_content_id
                 | replace('media-source://media_source/', '/media/', 1) | urlencode }}
```

### Example: single-family house (door + gate)

```
Initial setup:
  Host: 192.0.2.20
  Username: homeassistant
  Password: ****
  → auto-detects HTTPS:443

  Name: Home Intercom
  Camera: yes
  Doorbell: yes

Options flow (after setup):
  Relay 1 → Front Door, door, 2000 ms
  Relay 2 → Driveway Gate, gate, 15000 ms
```

Resulting entities:

- `camera.home_intercom_camera`
- `image.home_intercom_last_ring` *(snapshot taken at the last ring)*
- `image.home_intercom_last_access` *(snapshot taken at the last granted access)*
- `event.home_intercom_doorbell` *(one `ring` event per ring; auto-linked to the camera by HomeKit)*
- `binary_sensor.home_intercom_input_1` *(built-in input, existing entity preserved)*
- `binary_sensor.home_intercom_input_modul1_input1`, `binary_sensor.home_intercom_input_modul1_input2` *(one per additional input port; actual ports depend on the device and extension modules)*
- `binary_sensor.home_intercom_tamper_modul1_tamper` *(tamper input, when reported by the device)*
- `binary_sensor.home_intercom_relay_1_active` *(real cached relay state)*
- `sensor.home_intercom_sip_registration`
- `sensor.home_intercom_call_state` *(attribute: `active_session_id`)*
- `update.home_intercom_firmware` *(firmware availability and release notes, only when the device reports `firmwarePackage`)*
- `switch.home_intercom_front_door`
- `switch.home_intercom_output_relay1`, `switch.home_intercom_output_output1` *(physical outputs, disabled by default; actual ports depend on the device and extension modules)*
- `cover.home_intercom_driveway_gate`

### HomeKit video doorbell (UI-only)

Enable **Camera** and **Doorbell** in the 2N integration. Add **HomeKit Bridge** from **Settings > Devices & services**, select **Accessory** mode, and include **only the camera entity**. Pair it in Apple Home and enable notifications / HomePod chimes there. HomeKit automatically finds `event.<intercom>_doorbell` on the camera's device; do not expose the doorbell event as a separate accessory.

If the camera was already paired as an ordinary camera, remove that old pairing and recreate the accessory so Apple Home discovers the video doorbell. Do not expose the same camera through multiple bridges. Explicit YAML `linked_doorbell_sensor` targeting the event entity is still available as a fallback; see [HomeKit Integration](HOMEKIT_INTEGRATION.md).

### Two-way audio via SIP (optional)

This integration does not handle audio, but you can talk to the intercom from a Home Assistant dashboard over SIP, the same way the intercom talks to any SIP phone. It uses two community projects and the intercom's spare SIP account, with no changes to this integration:

- [Asterisk add-on](https://github.com/TECH7Fox/asterisk-hass-addons): a SIP server inside Home Assistant that also creates an extension for every HA person
- [SIP Core](https://github.com/TECH7Fox/sipcore-hass-integration) (HACS): a browser SIP client with a call popup and a contacts card

Setup outline:

1. Install the Asterisk add-on and add an extension for the intercom in its `custom/pjsip_custom.conf` (in the add-on's config folder). Edit that file rather than the add-on's web UI, which can lose devices and mangle special characters in passwords:

   ```ini
   [200]
   type=endpoint
   context=default
   disallow=all
   allow=g722,ulaw,alaw
   direct_media=no
   rtp_symmetric=yes
   force_rport=yes
   rewrite_contact=yes
   aors=200
   auth=200
   callerid="Front Door" <200>

   [200]
   type=auth
   auth_type=userpass
   username=200
   password=<a long random password>

   [200]
   type=aor
   max_contacts=1
   remove_existing=yes
   qualify_frequency=60
   ```

   Restart the add-on after editing.
2. On the intercom, configure the unused SIP account (usually **SIP 2**; leave SIP 1 alone if it is used by Control4 or another system): phone number and authentication ID `200`, the password from step 1, and Home Assistant's IP as domain, proxy and registrar (port 5060). Its registration state should change to **REGISTERED**.
3. Still on the intercom, set **Calling > Call Answering Mode (SIP2)** to **Automatic**. The default **Always Busy** answers every incoming call with busy, so calls from Home Assistant fail right after ringing. On firmware 3.x the field is labelled **Call Answering Mode (SIP)** and can be set per SIP account.
4. Install SIP Core and configure it under **Settings > Devices & services > SIP Core > Configure**. In `users:`, `ha_username` must exactly match the HA user's **ID** or **display name** (not the login username), and `extension` is that person's Asterisk extension. To show the intercom camera in the call popup, map the extension under `popup_config.extensions` to the camera entity from this integration.
5. Add a `custom:sip-contacts-card` with the intercom's extension to a dashboard and tap it to call.

Things to know:

- The dashboard must be opened over **HTTPS**. Browsers only allow microphone access on secure pages, so a plain `http://` URL (including the Companion app's internal URL) will not work.
- Tested on firmware 2.43. The 3.x configuration manual has the same answering mode options, but this setup has not been tried on a 3.x unit yet.
- Call setup is fast: in testing, the intercom answered and the audio was bridged within the same second, and audio started in about a second, also through a Cloudflare tunnel. Two-way audio over mobile data worked with SIP Core's default STUN server; some networks may need a TURN server.
- In the Companion app, SIP Core stays connected while the app is in the background. Browser tabs may disconnect when suspended and need a reload. Ringing a locked phone is not supported.
- Routing a real button press to Home Assistant means changing the intercom's directory or call settings, which can change how calls reach other systems such as Control4. That is not covered here.

### IO input sensors

Every port with type `input` in `/api/io/caps` and present in `/api/io/status`
gets a binary sensor, including extension-module inputs such as `modul1.input1`
and `modul1.input2`. Inputs are **enabled by default**. Their states come from
`InputChanged` events, with polling as a safety net. The existing `input1`
sensor keeps its identity and name on upgrade.

A port named `tamper` or ending in `.tamper` is exposed with the tamper device
class and the name "Tamper {port}". Its state comes directly from that IO port;
it is never updated by tamper log events. Without a physical tamper input,
the integration can add a [log-driven tamper sensor](#security-entities).

### Security entities

These entities are available even with the doorbell disabled. Each requires its
event to be listed in `/api/log/caps`.

| Entity | What it reports | Enabled by default |
|---|---|---|
| `binary_sensor.<intercom>_tamper` | Cover open. Only added when `/api/io/caps` confirms there is no tamper input. | Yes |
| `binary_sensor.<intercom>_unauthorized_door_open` | The door was forced open. | No |
| `binary_sensor.<intercom>_door_open_too_long` | The door remained open past the configured limit. | No |
| `event.<intercom>_silent_alarm` | Duress alarm, with `access_point` and `user_name` attributes. | No |
| `event.<intercom>_login_blocked` | Diagnostic event for a web login block, with the `source_address` attribute. | Yes |

Both door sensors need a door contact wired to an input and configured on the
intercom. The device may advertise the events even without a contact, so enable
the sensors in Home Assistant only after configuring one. The silent alarm
entity is disabled by default so it does not appear on a shared dashboard or
wall tablet unless you enable it.

The log-driven binary sensors start as `unknown` and reset to `unknown` on every
new log subscription: the device has no current-state API for these alarms, and
the integration could have missed an alarm ending. The next accepted event,
including an event from catch-up, sets the sensor (`in` = on, `out` = off).

All five events still fire on `2n_intercom_event` regardless of whether their
entities are enabled. See [the bus payloads and recorder settings](#event-bus-2n_intercom_event).
To keep user names and source addresses out of entity history as well, exclude
the silent alarm and login blocked entities in `recorder.exclude.entities`.

### Direct IO output switches

Each physical port with type `output` in `/api/io/caps` and present in
`/api/io/status` gets a switch, including module ports such as `modul1.relay1`.
The intercom's status LED (`led_secured`) is excluded. These switches are
**disabled by default**; enable only the outputs you need in the entity settings.
Their states come from `OutputChanged` events, with polling as a safety net.
They are **latching**, not pulses: turning an output on leaves it on until you
turn it off. There is no automatic turn-off timer.

**Warning: direct relay control bypasses the logical switch timing.** Turning
on a physical door relay such as `relay1` can leave the door **unlocked until
someone turns the output off**, even if the logical relay switch is configured
for a short pulse. A direct output switch is exposed even when a logical switch
or gate cover already controls that same relay. Prefer the existing logical
switch/cover for normal timed door or gate opening.

See [HTTP API account privileges](#http-api-account-privileges) for the required
output-control permission. Without it, output control raises an error in Home Assistant;
the device rejection is also logged with its code and description.

## Services

| Service | Purpose |
|---|---|
| `2n_intercom.answer_call` | Answer the active call session (or a specific `session_id`) |
| `2n_intercom.hangup_call` | Hang up the active call session (or a specific `session_id`) with optional `reason` (`normal` / `rejected` / `busy`) |
| `2n_intercom.grant_access` | Open an access point (`access_point`: `0` = entry, default; `1` = exit) on behalf of a directory `user` (UUID) |

All services target a config entry. From the UI use the **Target → Integration** picker; from YAML use `data.config_entry_id`. Pair `hangup_call` with `sensor.<intercom>_call_state`'s `active_session_id` attribute to terminate the exact session that triggered an automation.

Example actionable-notification snippet:

```yaml
- service: 2n_intercom.hangup_call
  data:
    session_id: "{{ state_attr('sensor.home_intercom_call_state', 'active_session_id') }}"
    reason: normal
```

### Grant access vs. switch entities

`grant_access` calls `/api/accesspoint/grantaccess`. Unlike the relay switch/cover entities (which drive `/api/switch/ctrl` directly), the device treats it as a real access attempt: **the user's access rights apply** (time profiles, blocked access points) and **the access is recorded in the device's access log** under that user (`ApiAccessRequested`). Use it when you need an audit trail of who opened the door from Home Assistant.

Requirements:

- **User** — every call needs a directory user UUID: pass `user` in the call or set the default **grant-access user** in the options flow (Device step). Without either the service fails with a clear error.
- **Device privilege** — see [HTTP API account privileges](#http-api-account-privileges) for the grant-access permission. Without it the service reports that the account may not grant access.
- The access point must be enabled on the device.

Any Home Assistant user can use the configured default. Omit `user` or pass the same UUID; the comparison ignores case and surrounding spaces. Only an administrator or a call with no Home Assistant user ID (for example, a system-triggered automation) may specify a different directory user or supply one when no default is configured. A script started by a non-admin keeps that user's context, so it cannot override the default either.

The service never reports success when the door did not open: a denial (`accessGranted: false`, e.g. `invalidCredential`, `accessBlocked`, `invalidAp`) raises an error including the device's reason.

```yaml
- service: 2n_intercom.grant_access
  data:
    access_point: 0
    user: "01234567-89AB-CDEF-0123-456789ABCDEF"
```

## Automation Examples

### Access event entity

`event.<intercom>_access` reports the same access types, in the same order, as
the [event bus](#event-bus-2n_intercom_event). A real access typically produces
two events: the credential event and then the access decision. On
`card_entered`, `code_entered` and `fingerprint_entered`, `granted` reflects
the intercom's `valid` flag: it tells you whether the credential is known,
not whether access was allowed. Use `user_authenticated` for the authentication
that opens the door and `user_rejected` for a rejection (with its `reason`
when provided). There are no synthetic `granted` or `denied` event types.

The entity carries `credential_type`, `access_point`, `direction`, `granted`,
`reason`, `state` and `user_name`, but no user UUID, session or raw credential.
**Privacy:** Home Assistant's recorder stores user names in the entity's
history unless you exclude the entity in `recorder.exclude.entities`. This
exclusion is separate from the one for the bus event.

To notify on successful access, replace the sample entity ID with yours. The
condition ignores startup/restore and unavailable transitions but allows
attribute changes when two events share the same timestamp.

```yaml
automation:
  - alias: "Notify when the intercom authenticates a user"
    triggers:
      - trigger: state
        entity_id: event.front_door_access
    conditions:
      - condition: template
        value_template: >-
          {{ trigger.from_state is not none
             and trigger.from_state.state != 'unavailable'
             and trigger.to_state is not none
             and trigger.to_state.state != 'unavailable'
             and trigger.to_state.attributes.event_type == 'user_authenticated' }}
    actions:
      - action: persistent_notification.create
        data:
          message: >-
            {{ trigger.to_state.attributes.user_name or 'A user' }} authenticated at the intercom.
```

### Event bus: `2n_intercom_event`

Listen in **Developer tools → Events**, or use an event trigger. Each accepted
access-control log event fires immediately in device order, including all events
in one pull batch. Each counted ring fires once, even when the doorbell entity is
disabled. Incoming calls never ring; the Called ID filter and opt-in
`ring_on_keypress` rules are unchanged. Other telemetry and directory changes do
not fire this event; security events are not included.

| `type` | Device log event / meaning |
|---|---|
| `ring` | A counted ring from `CallStateChanged`, `CallSessionStateChanged`, or opt-in `KeyPressed` |
| `card_entered` | `CardEntered` |
| `code_entered` | `CodeEntered` |
| `mobile_key_entered` | `MobKeyEntered` |
| `fingerprint_entered` | `FingerEntered` |
| `user_authenticated` | `UserAuthenticated` |
| `user_rejected` | `UserRejected` |
| `access_taken` | `AccessTaken` |
| `access_blocked` | `AccessBlocked` |
| `access_limited` | `AccessLimited` |
| `api_access_requested` | `ApiAccessRequested` |
| `tamper_switch` | `TamperSwitchActivated` |
| `unauthorized_door_open` | `UnauthorizedDoorOpen` |
| `door_open_too_long` | `DoorOpenTooLong` |
| `silent_alarm` | `SilentAlarm` |
| `login_blocked` | `LoginBlocked` |

All access payloads have the same keys; an unknown value is `null`. Ring payloads
have the four common keys plus only the known doorbell event attributes.

| Payload field | Applies to | Value |
|---|---|---|
| `device_id` | All | HA device registry id; `null` before the shared intercom device is registered |
| `config_entry_id` | All | Integration entry id; use it to distinguish intercoms |
| `type` | All | One of the types above |
| `timestamp` | All | ISO 8601 UTC; access and security events use device `utcTime` (current UTC if invalid/missing), rings use detection time |
| `credential_type` | Access | `card`, `code`, `mobile_key`, `fingerprint`, `api`, or `null` |
| `access_point` | Access | Integer access point, or `null` |
| `direction` | Access | Device direction, normalized to lowercase, or `null` |
| `granted` | Access | `true`, `false`, or `null` if unknown; on credential events this field can reflect credential validity, not the access decision |
| `reason` | Access | Device rejection reason, or `null` |
| `state` | Access | `in` / `out` for blocking/limiting, otherwise `null` |
| `user_uuid` | Access | Lowercase directory UUID, or `null` |
| `user_name` | Access | Best-effort display name, or `null` |
| `session` | Access | Device access session as a string, or `null` |
| `called_peer` | Ring | Called SIP peer, only when known |
| `button` | Ring | Integer call-button number, only when known |
| `caller_name`, `caller_number` | Ring | Caller metadata, only when known |

`UserAuthenticated` and `UserRejected` carry the user's `name` in the device
event. For the other access events, the name comes from the `dir/query` cache
and can be unknown. Events are never delayed or re-fired when a later directory
refresh fills in a missing name. Match on the stable `user_uuid`, or use
`user_authenticated`, which always carries the name on the documented device
event. `AccessTaken` does not gain user attribution from an earlier session event.

Security payloads add `state` (`in` / `out`) for the three binary alarms.
`silent_alarm` adds `access_point`, `session`, `user_uuid` and `user_name`
(from the event or the directory cache, if known). `login_blocked` adds
`source_address`.

PINs (`code`), card numbers (`uid`), mobile-key ids (`authid`), `reader` and other
raw parameters are never included. User names, UUIDs and source addresses are
not written to integration log lines. **Privacy:** HA's recorder stores these bus events,
including user names, UUIDs and source addresses, unless excluded. To avoid that history, add
`2n_intercom_event` to `recorder.exclude.event_types`; live automation triggers
still work. Diagnostics expose only the event name, supported types derived from
the active subscription, and integer counts per fired type since setup.

Person arrives (replace the sample name; add `config_entry_id` or `device_id`
to `event_data` to restrict this to one intercom):

```yaml
automation:
  - alias: "Notify when a person arrives"
    trigger:
      - platform: event
        event_type: 2n_intercom_event
        event_data:
          type: user_authenticated
          user_name: "Example Person"
    action:
      - service: persistent_notification.create
        data:
          message: "{{ trigger.event.data.user_name }} authenticated at the intercom."
```

Wrong PIN (the PIN itself is never available):

```yaml
automation:
  - alias: "Notify on a rejected PIN"
    trigger:
      - platform: event
        event_type: 2n_intercom_event
        event_data:
          type: code_entered
          granted: false
    action:
      - service: persistent_notification.create
        data:
          message: "A PIN was rejected at the intercom."
```

### Blueprint: Doorbell notification with answer/hangup

A ready-to-use blueprint is included at [`blueprints/doorbell_notification_answer_hangup.yaml`](blueprints/doorbell_notification_answer_hangup.yaml). Select the doorbell **event** entity and a mobile notification service. It sends a camera snapshot and action buttons to answer or hang up the call. The enabled camera and call-state sensor are found on the event entity's device, so renamed entity IDs and multiple intercoms are supported. Enable both entities before using the blueprint.

Set the optional **Door relay** (`unlock_entity`) to a 2N switch on the same intercom to add an **Unlock** button. Leave it empty to keep just **Answer** and **Hang Up**. Unlock uses `switch.turn_on`; it needs no directory user or additional privilege beyond normal relay control. If the selected relay belongs to another intercom, the automation stops with an error before sending the notification.

The automation waits **30 seconds** for a button tap. Unlock is unique to that run, so an old notification or one from another intercom cannot unlock this door. **Security:** Unlock requests device authentication on iOS. Other platforms may not ask, so only enable it for trusted phones.

To import:

1. Copy the YAML file into your `config/blueprints/automation/2n_intercom/` directory
2. Reload automations
3. Create a new automation from the blueprint and select your doorbell event and notification service. Existing automations that already use the event entity need no changes; reselect the event entity only if migrating from before v1.5.0.

### Dashboard card for a ringing call

Add this as a manual dashboard card. Replace the call-state sensor, camera,
relay switch, and config entry ID with those of the same intercom. The card is
only visible while the sensor reports `ringing`. Answer and Hang up act on the
active call; the dashboard's Unlock button asks for confirmation before turning
on the relay. This is separate from the mobile notification's 30-second wait
and device authentication.

```yaml
type: conditional
conditions:
  - condition: state
    entity: sensor.home_intercom_call_state
    state: ringing
card:
  type: vertical-stack
  cards:
    - type: picture-entity
      entity: camera.home_intercom_camera
    - type: horizontal-stack
      cards:
        - type: button
          name: Answer
          icon: mdi:phone
          tap_action:
            action: perform-action
            perform_action: 2n_intercom.answer_call
            data:
              config_entry_id: "0123456789abcdef0123456789abcdef"
        - type: button
          name: Unlock
          icon: mdi:lock-open
          tap_action:
            action: perform-action
            perform_action: switch.turn_on
            target:
              entity_id: switch.home_intercom_relay_1
            confirmation:
              text: Unlock the door?
        - type: button
          name: Hang up
          icon: mdi:phone-hangup
          tap_action:
            action: perform-action
            perform_action: 2n_intercom.hangup_call
            data:
              config_entry_id: "0123456789abcdef0123456789abcdef"
              reason: rejected
```

### Filter a doorbell ring by call-button number

Use the optional integer `button` attribute to select a call button without adding
another doorbell entity or changing the Called ID filter. For a state trigger on
the event entity, the attribute is `trigger.to_state.attributes.button`, not
`trigger.event.attributes.button`. The example uses `.get('button')` so a ring
without a known button does not match. Numbers other than 1 are not yet verified
on real hardware.

```yaml
automation:
  - alias: "Notify on call button 2"
    trigger:
      - platform: state
        entity_id: event.home_intercom_doorbell
    condition:
      - condition: template
        value_template: >
          {{ trigger.from_state is not none
             and trigger.from_state.state != 'unavailable'
             and trigger.to_state is not none
             and trigger.to_state.state not in ['unknown', 'unavailable']
             and trigger.to_state.state != trigger.from_state.state
             and trigger.to_state.attributes.get('event_type') == 'ring'
             and not trigger.to_state.attributes.get('restored', false)
             and trigger.to_state.attributes.get('button') == 2 }}
    action:
      - service: persistent_notification.create
        data:
          message: "Call button {{ trigger.to_state.attributes.button }} was pressed."
```

### Quick YAML example: open door on doorbell

```yaml
automation:
  - alias: "Auto-open door on ring"
    trigger:
      - platform: state
        entity_id: event.home_intercom_doorbell
    condition:
      - condition: template
        value_template: >
          {{ trigger.from_state is not none
             and trigger.from_state.state != 'unavailable'
             and trigger.to_state is not none
             and trigger.to_state.state not in ['unknown', 'unavailable']
             and trigger.to_state.state != trigger.from_state.state
             and trigger.to_state.attributes.get('event_type') == 'ring'
             and not trigger.to_state.attributes.get('restored', false) }}
    action:
      - service: switch.turn_on
        target:
          entity_id: switch.home_intercom_relay_1
```

## 2N API Endpoints Used

The integration negotiates Basic vs Digest per request — see the **Authentication** section above.

| Endpoint | Purpose |
|---|---|
| `/api/system/info` | Device identity, installed firmware version and firmware package |
| `/api/system/restart` | Restart button (GET; requires System - Control) |
| `/api/call/status` | Baseline call state (safety-net poll) |
| `/api/call/answer`, `/api/call/hangup` | Service backends |
| `/api/log/caps` | Which log events the device supports, including access-control and security events |
| `/api/log/subscribe`, `/api/log/pull`, `/api/log/unsubscribe` | Push-driven event stream |
| `/api/dir/query` | Ringing-account peers, grant-access users, user names for access events |
| `/api/accesspoint/grantaccess` | `grant_access` service backend |
| `/api/switch/caps`, `/api/switch/status`, `/api/switch/ctrl` | Relay control + cached state |
| `/api/io/caps`, `/api/io/status` | Physical input/output discovery + cached state |
| `/api/io/ctrl` | Direct latching output control (requires I/O control privilege) |
| `/api/phone/status` | SIP registration sensor |
| `/api/camera/caps` | Discover MJPEG capability + resolutions |
| `/api/camera/snapshot` (with/without `fps`) | JPEG snapshot + MJPEG live view |
| RTSP stream | Optional, only when the device licence exposes it |
| `https://update.2n.cz/hip/<firmwarePackage>/<track>/?current_ver=<swVersion>&ui_lang=en` | Public firmware availability and release notes (GET, no device credentials; 204 = up to date) |

No device firmware endpoints (`/api/firmware`, apply/reject, `/api/autoupdate/*`)
are called. Firmware installation is performed by the user in the device web UI.

## Data Updates

The integration uses two data channels:

- **Event subscriptions (primary)** — `/api/log/subscribe` + `/api/log/pull` long-poll loop. Subscribes to `CallStateChanged`, `CallSessionStateChanged`, `SwitchStateChanged`, `InputChanged`, `OutputChanged`, `RegistrationStateChanged`, `ConfigurationChanged`, `CapabilitiesChanged`, `DeviceState`, (when available) `MotionDetected`, and the access-control and security events plus `DirectoryChanged` that the device lists in `/api/log/caps`. State changes arrive within ~1 second. After a failed pull, the listener resubscribes and requests up to 30 seconds of recent events, skipping duplicates. It forces a full baseline refresh after each reconnect
  - An unexpected error processing an event skips that event; an error publishing state does not interrupt the next pull. Unexpected errors elsewhere in the subscription cycle trigger a retry.
- **Backup polling (safety net)** — the coordinator polls status endpoints (`switch/status`, `io/status`, `phone/status`, `call/status`, `system/info`) at the configured interval (default 60 seconds). This picks up state changes missed during subscription gaps, including installed firmware changes. Polling does not reconstruct events such as rings
- **Static caps** — `switch/caps`, `io/caps`, and camera transport info are fetched once at setup and cached. Switch caps are also refreshed on `ConfigurationChanged` / `CapabilitiesChanged` events and after each successful log (re)subscription. Polling refreshes switch caps only when uncached or at least 10 minutes after the last successful fetch, regardless of the scan interval; failed refreshes retain the cache and can retry on subsequent polls
- **Firmware catalog** — the update entity uses a separate six-hour timer and HA's shared HTTP session, never the device's authenticated session. Catalog failures do not affect the coordinator or log subscription

## Use Cases

- **Video doorbell** — camera snapshot + event-driven ring notification via mobile app
- **Door opening** — trigger relay via switch entity from automations, dashboards, or HomeKit
- **Gate control** — garage-door-style open/close via cover entity
- **Call management** — answer or reject incoming calls from automations using the `answer_call` / `hangup_call` services
- **Audited door opening** — open the door as a specific directory user with `grant_access`, so the access shows up in the device's access log
- **Multi-button setups** — filter automations by the optional `button` attribute, or filter doorbell events by ringing account (peer). Only button 1 has been verified on real hardware
- **HomeKit bridge** — expose camera as video doorbell, relays as switches/garage doors in Apple Home

## Known Limitations

- **No two-way audio in the integration** — Home Assistant 2026.11 added two-way audio for cameras (Labs preview) over the RTSP ONVIF backchannel through go2rtc. This integration does not offer that stream yet. On firmware 3.x it also needs a go2rtc fix that is merged upstream but not yet in a release shipped with Home Assistant. Two-way talk works today over SIP without this integration, see [Two-way audio via SIP](#two-way-audio-via-sip-optional)
- **RTSP requires a separate license** — the 2N RTSP server is a paid feature; without it, only MJPEG streaming is available
- **RTSP credentials are independent** — the RTSP server has its own user database; HTTP API credentials do not work for RTSP
- **No gate position feedback** — the IP Verso has no gate-position sensor; cover entities use optimistic state transitions
- **Single camera source** — only one camera source (internal or external) can be active per config entry
- **Firmware < 2.40 unsupported** — older firmware versions use a different API surface
- **Control4 DS2: no firmware update entity** — the door station reports an empty `firmwarePackage`, so the 2N update server can't be queried. Updates come from Control4 ([Firmware updates](#firmware-updates))
- **Control4 DS2 / DS2 Mini: relays may not switch** — on some Control4 installs a relay command succeeds at the API level (the station even shows the door-open icon) but nothing switches, because the lock or gate is wired to Control4 hardware rather than to the 2N relay. The 2N HTTP API cannot see or control that wiring ([#10](https://github.com/mastalir1980/ha-2N-intercom/issues/10))

## Troubleshooting

### Cannot Connect during setup
- Verify IP/port/credentials and protocol; firewall; SSL trust if HTTPS
- The same username and password must be valid for **both** Basic and Digest auth on the device — if the device rejects one of the schemes, every endpoint that uses it will fail. Configure the account under **Services → HTTP API → Account** on the 2N web UI

### Camera entity has no live view
- Confirm `camera/caps` returns `mjpeg.fps_min`/`fps_max` (the integration's transport probe runs once at setup; reload the entry after changing camera caps on the device)
- Open the entity attributes — `live_view_selected_mode` should be `mjpeg`, `mjpeg_available` should be `true`

### RTSP stream not working
- Make sure the RTSP server licence is enabled on the device
- Configure RTSP credentials in the integration's options flow (Settings → Devices & Services → 2N Intercom → Configure → Camera step). The RTSP server has its own user database — HTTP API credentials do **not** work for RTSP
- Create an RTSP user on the device: **Services → Streaming → RTSP Server → User Database**
- The entity attributes should show `rtsp_available: true` and `live_view_selected_mode: rtsp` when RTSP is working
- If RTSP credentials are wrong, the integration logs a warning and falls back to MJPEG

### Doorbell not triggering
- Ring detection is exclusively event-driven via the log subscription — there is no polling fallback for ring events
- Open the integration's diagnostics; the log subscription id should be set
- Press the button and watch `event.<intercom>_doorbell` — a new timestamp with `event_type: ring` should appear within ~1 s
- If a specific Called ID does not ring, enable debug logging for `custom_components.2n_intercom`. Every call event records its state, direction/originator, session, canonical peers, configured canonical filter (`all` for All calls) and decision (`rang`, `filtered by peer` or `not a ring`). Only intercom-started calls ring, even with `All calls`
- Repeated failures back off up to 60 seconds. A short gap can be recovered when the intercom supports log history, but rings outside the catch-up window or during a Home Assistant restart may be lost

### Entities are missing or unavailable although the device is reachable

The intercom can answer a request with an error instead of data, for example when
the HTTP API account lacks a privilege. The integration then reports it instead of
showing empty entities:

- **Repair issue "HTTP API account … lacks the … privilege"** (Settings > System >
  Repairs): the device refused a relay, I/O, camera or directory request. Grant the
  named privilege under **Services > HTTP API** on the intercom (see
  [HTTP API account privileges](#http-api-account-privileges)); the issue disappears
  after the next successful request. If your model does not offer that privilege,
  ignore the issue; the related entities are not available on that model.
- **All entities unavailable** and the log line `Device refused every essential API
  call`: the device refused both the phone and the call status request. The message
  names the 2N error; `code=7 invalid connection type` means the HTTP API service
  accepts only HTTPS (use **Reconfigure** to switch the protocol), codes 8 to 10 mean
  the account may not use the Phone/Calls service.
- A feature the model does not have (2N error code 1, for example no inputs or no
  camera) is switched off quietly: one informational log line, no Repair issue.
- Devices without telephony (for example 2N Access Unit) return code 1 for both
  phone and call status. Relays and I/O still load when at least one of their API
  requests succeeds in each refresh. SIP registration and call state sensors
  are omitted, and phone/call status is not polled again until reload.
  `answer_call` and `hangup_call` report that the device has no telephony support.

### Sharing diagnostics

Download diagnostics from the integration's menu in **Settings > Devices & services**
when reporting a problem. Credentials, serial numbers, MAC addresses, SIP identities,
call peers and access-event user identities are redacted; caller details are not
included. Device identifiers embedded in entry titles or saved device names are
masked too. Firmware/hardware versions, model variant, capabilities, registration
state and connection host/port remain readable for troubleshooting. Review the
remaining connection details and custom names before posting the file publicly.

### Reauth notification keeps appearing
- Credentials really are wrong, or the device locked the account. Check the 2N web UI under **Services → HTTP API → Account** and re-enter the password through the reauth flow

## Development

### Project Structure

```
custom_components/2n_intercom/
├── __init__.py              # Integration setup, services, listener lifecycle
├── api.py                   # 2N API client (Basic + Digest auth)
├── coordinator.py           # DataUpdateCoordinator + push log loop
├── config_flow.py           # User / reauth / reconfigure / options flows
├── const.py                 # Constants
├── entity.py                # Shared TwoNIntercomEntity base
├── camera.py                # MjpegCamera-based camera platform
├── image.py                 # Last-ring snapshot image
├── binary_sensor.py         # Input, relay-active, motion and security sensors
├── event.py                 # Doorbell, access and security event entities
├── sensor.py                # SIP registration + call state diagnostic sensors
├── button.py                # Optional intercom restart button
├── update.py                # Informational firmware update entity + six-hour timer
├── firmware.py              # Unauthenticated public firmware catalog checks
├── web.py                   # Shared credential-free device web UI URL
├── switch.py                # Door relay platform
├── cover.py                 # Gate relay platform
├── manifest.json
├── services.yaml
├── strings.json
├── icons.json
└── translations/
    ├── en.json
    ├── de.json
    └── cs.json
```

### Tests

Use Python 3.12+. The offline blueprint checks use test-only Jinja2 and PyYAML;
the integration still has no external runtime requirements.

```bash
python3 -m pip install -r tests/requirements.txt
python3 -m unittest discover -s tests -t tests
python3 validate.py                              # manifest + HACS compliance
python3 -m py_compile custom_components/2n_intercom/*.py
```

## Version History

See [CHANGELOG.md](CHANGELOG.md) for the full release notes.

## License

See [LICENSE](LICENSE).

## Credits

Originally created by [mastalir1980](https://github.com/mastalir1980/ha-2N-intercom) for the Home Assistant community. The HA 2026.4+ remediation, MJPEG-first camera, push-driven event handling, real-state status entities, answer/hangup services, and dual-auth client live in this [savek-cc](https://github.com/savek-cc/ha-2N-intercom) fork.

## Support

Open an issue in the [2N Intercom issue tracker](https://github.com/mastalir1980/ha-2N-intercom/issues).
