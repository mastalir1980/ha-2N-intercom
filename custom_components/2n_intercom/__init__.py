"""The 2N Intercom integration."""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_USERNAME,
    EVENT_HOMEASSISTANT_STOP,
)
from homeassistant.core import Event, HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.typing import ConfigType

from .api import (
    TwoNAPIError,
    TwoNAuthenticationError,
    TwoNConnectionError,
    TwoNDeviceRejectedError,
    TwoNIntercomAPI,
)
from .const import (
    ACCESS_POINT_ENTRY,
    ACCESS_POINTS,
    CONF_ALLOW_INSECURE,
    CONF_CALLED_ID,
    CONF_ENABLE_CAMERA,
    CONF_ENABLE_DOORBELL,
    CONF_EVENT_PICTURE_RETENTION_DAYS,
    CONF_SAVE_EVENT_PICTURES,
    CONF_RING_ON_KEYPRESS,
    CONF_GRANT_ACCESS_USER,
    CONF_MAC,
    CONF_PROTOCOL,
    CONF_RELAY_DEVICE_TYPE,
    CONF_RELAY_NUMBER,
    CONF_RELAYS,
    CONF_RTSP_PASSWORD,
    CONF_RTSP_USERNAME,
    CONF_SCAN_INTERVAL,
    CONF_VERIFY_SSL,
    DEFAULT_ALLOW_INSECURE,
    DEFAULT_ENABLE_CAMERA,
    DEFAULT_ENABLE_DOORBELL,
    DEFAULT_SAVE_EVENT_PICTURES,
    DEFAULT_RING_ON_KEYPRESS,
    DEFAULT_PROTOCOL,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_VERIFY_SSL,
    DEVICE_TYPE_GATE,
    DOMAIN,
    EVENT_PICTURE_CLEANUP_INTERVAL,
    EVENT_PICTURE_RETENTION_MIN,
    EVENT_PICTURE_RETENTION_MAX,
    SCAN_INTERVAL_MAX,
    SCAN_INTERVAL_MIN,
)
from .coordinator import (
    TwoNIntercomCoordinator,
    TwoNIntercomRuntimeData,
    async_delete_api_privilege_issues,
    async_delete_basic_auth_issue,
)
from .event_pictures import EventPictureStore, resolve_media_location
from .relay_options import get_hidden_relays

if TYPE_CHECKING:
    from .coordinator import TwoNIntercomConfigEntry

_LOGGER = logging.getLogger(__name__)
_VALID_HANGUP_REASONS = {"normal", "rejected", "busy"}

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


def _get_option(entry: TwoNIntercomConfigEntry | ConfigEntry, key: str, default: object = None) -> object:
    """Return a behavioral option, preferring entry.options over entry.data."""
    if key in entry.options:
        return entry.options[key]
    return entry.data.get(key, default)


def _get_platforms(
    entry: TwoNIntercomConfigEntry | ConfigEntry,
    camera_present: bool | None = None,
) -> list[str]:
    """Get list of platforms to set up based on configuration.

    ``camera_present`` is the coordinator's detection result: only a
    definitive ``False`` (the device reported that it has no camera)
    drops the camera platforms; ``None`` (unknown) follows the option.
    """
    platforms: list[str] = []

    if camera_present is not False and _get_option(
        entry, CONF_ENABLE_CAMERA, DEFAULT_ENABLE_CAMERA
    ):
        platforms.append("camera")
        # The snapshot images need the camera, so they follow it.
        platforms.append("image")

    if _get_option(entry, CONF_ENABLE_DOORBELL, DEFAULT_ENABLE_DOORBELL):
        platforms.append("binary_sensor")
    platforms.append("event")

    # Switch platform is always loaded — it auto-detects enabled relays
    # from the device's switch/caps endpoint. Cover is only added when
    # the user has configured a visible relay as gate-type.
    platforms.append("switch")

    relays_raw = _get_option(entry, CONF_RELAYS, [])
    relays: list[Any] = list(relays_raw) if isinstance(relays_raw, list) else []
    hidden_relays = get_hidden_relays(entry)
    if any(
        r.get(CONF_RELAY_DEVICE_TYPE) == DEVICE_TYPE_GATE
        and r.get(CONF_RELAY_NUMBER) not in hidden_relays
        for r in relays
        if isinstance(r, dict)
    ):
        platforms.append("cover")

    platforms.append("sensor")
    platforms.append("update")
    platforms.append("button")

    return platforms


def _is_entry_loaded(entry: ConfigEntry) -> bool:
    """Return True when the entry is actually loaded with valid runtime data."""
    # ConfigEntryState.LOADED is the canonical check in real HA.
    # The fallback handles test stubs that don't expose ConfigEntryState.
    state = getattr(entry, "state", None)
    if state is not None:
        loaded_state = getattr(
            type(state), "LOADED", None
        ) or getattr(state, "LOADED", None)
        if loaded_state is not None and state != loaded_state:
            return False
    return isinstance(
        getattr(entry, "runtime_data", None), TwoNIntercomRuntimeData
    )


def _get_loaded_entries(hass: HomeAssistant) -> list[ConfigEntry]:
    """Return 2N Intercom config entries that are actually loaded."""
    return [
        entry
        for entry in hass.config_entries.async_entries(DOMAIN)
        if _is_entry_loaded(entry)
    ]


def _resolve_service_entry(
    hass: HomeAssistant,
    service_data: dict[str, Any],
) -> ConfigEntry:
    """Return the target config entry for a service call.

    Raises ``ServiceValidationError`` for bad user input (wrong
    config_entry_id, ambiguous target) and ``HomeAssistantError`` for
    runtime problems (no loaded entries).
    """
    entries = _get_loaded_entries(hass)
    if not entries:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="no_loaded_entries",
        )

    config_entry_id = service_data.get("config_entry_id")
    if config_entry_id:
        for entry in entries:
            if str(entry.entry_id) == str(config_entry_id):
                return entry
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="entry_not_loaded",
            translation_placeholders={"config_entry_id": str(config_entry_id)},
        )

    if len(entries) > 1:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="ambiguous_entry",
        )

    return entries[0]


def _resolve_session_id(
    runtime: TwoNIntercomRuntimeData,
    service_data: dict[str, Any],
) -> str:
    """Return the call session id to act on."""
    session_id = service_data.get("session_id")
    if session_id is not None and str(session_id).strip():
        return str(session_id).strip()

    coordinator_session_id = getattr(runtime.coordinator, "active_session_id", None)
    if coordinator_session_id is not None and str(coordinator_session_id).strip():
        return str(coordinator_session_id).strip()

    raise HomeAssistantError(
        translation_domain=DOMAIN,
        translation_key="no_active_session",
    )


def _extract_session_ids_from_status(status: Any) -> list[str]:
    """Pull session ids out of /api/call/status `result` payload."""
    if not isinstance(status, dict):
        return []
    sessions = status.get("sessions")
    if not isinstance(sessions, list):
        return []
    out: list[str] = []
    for session in sessions:
        if not isinstance(session, dict):
            continue
        raw = session.get("session")
        if raw is None:
            continue
        text = str(raw).strip()
        if text:
            out.append(text)
    return out


def _resolve_access_point(service_data: dict[str, Any]) -> int:
    """Return the grant_access access point (0 = entry, 1 = exit)."""
    raw = service_data.get("access_point", ACCESS_POINT_ENTRY)
    if raw is None:
        return ACCESS_POINT_ENTRY
    access_point = -1
    if isinstance(raw, int) and not isinstance(raw, bool):
        access_point = raw
    elif isinstance(raw, float) and raw.is_integer():
        access_point = int(raw)
    elif isinstance(raw, str) and raw.strip().isdigit():
        access_point = int(raw.strip())
    if access_point not in ACCESS_POINTS:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="grant_access_invalid_access_point",
            translation_placeholders={"access_point": str(raw)},
        )
    return access_point


def _resolve_grant_user(
    entry: ConfigEntry, service_data: dict[str, Any]
) -> str:
    """Return the directory user uuid for grant_access (call > options)."""
    for candidate in (
        service_data.get("user"),
        _get_option(entry, CONF_GRANT_ACCESS_USER),
    ):
        if isinstance(candidate, str) and candidate.strip():
            return candidate.strip()
    raise ServiceValidationError(
        translation_domain=DOMAIN,
        translation_key="grant_access_no_user",
    )


async def _async_check_grant_user_override(
    hass: HomeAssistant, entry: ConfigEntry, user_id: str | None, user: str
) -> None:
    """Require an administrator for a user-context override of the default."""
    if user_id is None:
        return
    default_user = _get_option(entry, CONF_GRANT_ACCESS_USER)
    if (
        isinstance(default_user, str)
        and user.casefold() == default_user.strip().casefold()
    ):
        return
    caller = await hass.auth.async_get_user(user_id)
    if caller is None or not caller.is_admin:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="grant_access_user_not_allowed",
        )


async def _async_grant_access(
    runtime: TwoNIntercomRuntimeData, access_point: int, user: str
) -> None:
    """Call grantaccess and translate every non-granted outcome to an error."""
    placeholders = {"access_point": str(access_point)}
    try:
        result = await runtime.api.async_grant_access(access_point, user)
    except TwoNAuthenticationError as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="grant_access_unauthorized",
            translation_placeholders=placeholders,
        ) from err
    except TwoNDeviceRejectedError as err:
        translation_key = {
            "unsupported": "grant_access_unsupported",
            "permission": "grant_access_unauthorized",
            "rejected": "grant_access_ap_disabled",
        }.get(err.kind, "grant_access_failed")
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key=translation_key,
            translation_placeholders={**placeholders, "error": str(err)},
        ) from err
    except (TwoNConnectionError, TwoNAPIError) as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="grant_access_failed",
            translation_placeholders={**placeholders, "error": str(err)},
        ) from err

    if not result.granted:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="grant_access_denied",
            translation_placeholders={
                **placeholders,
                "reason": result.reason or "unknown",
            },
        )


def _register_call_services(hass: HomeAssistant) -> None:
    """Register the integration services once per Home Assistant instance."""
    if hass.services.has_service(DOMAIN, "answer_call"):
        return

    async def _async_answer_call(call: Any) -> None:
        service_data = dict(getattr(call, "data", {}) or {})
        entry = _resolve_service_entry(hass, service_data)
        runtime: TwoNIntercomRuntimeData = entry.runtime_data
        if runtime.coordinator.telephony_supported is False:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="telephony_not_supported",
            )
        session_id = _resolve_session_id(runtime, service_data)
        if not await runtime.api.async_answer_call(session_id):
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="answer_call_failed",
                translation_placeholders={"session_id": session_id},
            )

    async def _async_hangup_call(call: Any) -> None:
        """Hang up active 2N call sessions.

        Idempotent: if no session id is supplied and no session can be
        discovered live on the device, the call is treated as a successful
        no-op (the desired post-condition — no active call — already holds).
        When the caller does not pin a specific session, every active session
        on the device is hung up so a stale cached id can never strand a real
        ringing call.

        ``reason`` is only forwarded to the device when the caller passes an
        explicit valid value. The default leaves it unset, because firmware
        2.50.0.76.2 silently ignores hangups carrying a ``reason`` for
        outgoing-ringing sessions while still answering ``success: true``.
        """
        service_data = dict(getattr(call, "data", {}) or {})
        entry = _resolve_service_entry(hass, service_data)
        runtime: TwoNIntercomRuntimeData = entry.runtime_data
        api = runtime.api
        coordinator = runtime.coordinator

        if coordinator.telephony_supported is False:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="telephony_not_supported",
            )

        raw_reason = service_data.get("reason")
        reason: str | None = None
        if raw_reason is not None:
            if not isinstance(raw_reason, str) or not raw_reason.strip():
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="invalid_hangup_reason",
                    translation_placeholders={
                        "reason": str(raw_reason),
                        "valid": ", ".join(sorted(_VALID_HANGUP_REASONS)),
                    },
                )
            normalized_reason = raw_reason.strip().lower()
            if normalized_reason not in _VALID_HANGUP_REASONS:
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="invalid_hangup_reason",
                    translation_placeholders={
                        "reason": raw_reason,
                        "valid": ", ".join(sorted(_VALID_HANGUP_REASONS)),
                    },
                )
            reason = normalized_reason

        explicit_session = service_data.get("session_id")
        if explicit_session is not None and str(explicit_session).strip():
            session_id = str(explicit_session).strip()
            if not await api.async_hangup_call(session_id, reason=reason):
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="hangup_call_failed",
                    translation_placeholders={
                        "session_id": session_id,
                        "reason": reason or "",
                    },
                )
            return

        # No explicit session id — ask the device for the live truth instead
        # of trusting whatever the coordinator last cached. This avoids two
        # observed failure modes: (1) the cached active_session_id was already
        # cleared by the polling loop, and (2) it points at a session the
        # device has since terminated, in which case the device returns
        # code 14 "session not found".
        try:
            status = await api.async_get_call_status()
        except Exception as err:  # noqa: BLE001 — surface as service error
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="call_status_query_failed",
                translation_placeholders={"error": str(err)},
            ) from err

        _LOGGER.debug(
            "2n_intercom.hangup_call: live /api/call/status payload = %s",
            status,
        )

        live_sessions = _extract_session_ids_from_status(status)
        cached = getattr(coordinator, "active_session_id", None)
        _LOGGER.debug(
            "2n_intercom.hangup_call: extracted live sessions=%s, coordinator cached=%s",
            live_sessions,
            cached,
        )
        if not live_sessions:
            # Fall back to whatever the coordinator thought was active so a
            # very-recently-ended call still gets a best-effort hangup;
            # otherwise this is a genuine no-op and we succeed silently.
            if cached is not None and str(cached).strip():
                live_sessions = [str(cached).strip()]
            else:
                _LOGGER.debug(
                    "2n_intercom.hangup_call: no active call sessions; nothing to do"
                )
                return

        failures: list[str] = []
        for session_id in live_sessions:
            _LOGGER.debug(
                "2n_intercom.hangup_call: dispatching hangup for session=%s reason=%s",
                session_id,
                reason,
            )
            ok = await api.async_hangup_call(session_id, reason=reason)
            _LOGGER.debug(
                "2n_intercom.hangup_call: hangup session=%s result=%s",
                session_id,
                ok,
            )
            if not ok:
                failures.append(session_id)

        if failures:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="hangup_partial_failure",
                translation_placeholders={
                    "sessions": ", ".join(failures),
                    "reason": reason or "",
                },
            )

    async def _async_grant_access_service(call: ServiceCall) -> None:
        """Ask the device to grant access on behalf of a directory user.

        Unlike the relay switches this goes through the device's access
        control, so the user's rights apply and the access is logged.
        """
        service_data = dict(getattr(call, "data", {}) or {})
        entry = _resolve_service_entry(hass, service_data)
        runtime: TwoNIntercomRuntimeData = entry.runtime_data
        access_point = _resolve_access_point(service_data)
        user = _resolve_grant_user(entry, service_data)
        requested_user = service_data.get("user")
        if isinstance(requested_user, str) and requested_user.strip():
            await _async_check_grant_user_override(hass, entry, call.context.user_id, user)
        await _async_grant_access(runtime, access_point, user)

    hass.services.async_register(DOMAIN, "answer_call", _async_answer_call)
    hass.services.async_register(DOMAIN, "hangup_call", _async_hangup_call)
    hass.services.async_register(
        DOMAIN, "grant_access", _async_grant_access_service
    )


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up 2N Intercom services (action-setup rule)."""
    _register_call_services(hass)
    return True


async def async_setup_entry(
    hass: HomeAssistant, entry: TwoNIntercomConfigEntry
) -> bool:
    """Set up 2N Intercom from a config entry."""
    # Connection identity lives in entry.data (set by initial setup / reauth /
    # reconfigure). Behavioral preferences live in entry.options (set by the
    # options flow). This separation ensures reauth/reconfigure always win for
    # connection fields and the options flow cannot shadow them.
    conn = entry.data
    verify_ssl = conn.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL)
    allow_insecure = bool(
        _get_option(entry, CONF_ALLOW_INSECURE, DEFAULT_ALLOW_INSECURE)
    )

    import aiohttp as _aiohttp  # local import — only needed here for the middleware

    def _create_session() -> _aiohttp.ClientSession:
        return async_create_clientsession(
            hass,
            verify_ssl=verify_ssl,
            middlewares=(
                _aiohttp.DigestAuthMiddleware(
                    conn[CONF_USERNAME],
                    conn[CONF_PASSWORD],
                    preemptive=False,
                ),
            ),
        )

    # RTSP credentials are optional and live in entry.options because the
    # 2N RTSP server has its own user database, independent of the HTTP
    # API accounts configured in entry.data.
    rtsp_username = str(_get_option(entry, CONF_RTSP_USERNAME) or "") or None
    rtsp_password = str(_get_option(entry, CONF_RTSP_PASSWORD) or "") or None

    api = TwoNIntercomAPI(
        host=conn[CONF_HOST],
        port=conn[CONF_PORT],
        username=conn[CONF_USERNAME],
        password=conn[CONF_PASSWORD],
        protocol=conn.get(CONF_PROTOCOL, DEFAULT_PROTOCOL),
        verify_ssl=verify_ssl,
        session=_create_session(),
        session_factory=_create_session,
        # A separate invocation gives log requests their own Digest state.
        log_session_factory=_create_session,
        rtsp_username=rtsp_username,
        rtsp_password=rtsp_password,
        allow_insecure=allow_insecure,
    )

    # Honour the per-entry polling interval from the options flow when set,
    # falling back to the module default. Out-of-bounds values are clamped so
    # a hand-edited entry can't accidentally hammer the device or stall ring
    # detection — the options-flow selector enforces the same range.
    raw_scan_interval = _get_option(entry, CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
    try:
        scan_interval = int(str(raw_scan_interval))
    except (TypeError, ValueError):
        scan_interval = DEFAULT_SCAN_INTERVAL
    scan_interval = max(SCAN_INTERVAL_MIN, min(scan_interval, SCAN_INTERVAL_MAX))

    coordinator = TwoNIntercomCoordinator(
        hass,
        api,
        scan_interval=scan_interval,
        called_id=str(_get_option(entry, CONF_CALLED_ID) or "") or None,
        config_entry=entry,
        ring_snapshot_enabled=bool(
            _get_option(entry, CONF_ENABLE_CAMERA, DEFAULT_ENABLE_CAMERA)
        ),
        ring_on_keypress=bool(
            _get_option(entry, CONF_RING_ON_KEYPRESS, DEFAULT_RING_ON_KEYPRESS)
        ),
    )

    # Resolve static device descriptors (system info, switch/io caps, camera
    # transport) once at setup so the per-tick refresh stays focused on real
    # status data and doesn't burn ~17k requests/day re-fetching constants.
    await coordinator.async_initialize_static_caches()
    await coordinator.async_config_entry_first_refresh()

    # Backfill the MAC address for entries set up before SSDP discovery
    # existed — it's what lets discovery recognize this device again (and
    # update its host) regardless of serial_number's format, which varies
    # by rebrand (e.g. a Control4 part number instead of the MAC).
    if CONF_MAC not in entry.data:
        raw_mac = coordinator.system_info.get("macAddr")
        if raw_mac:
            mac = str(raw_mac).replace(":", "").replace("-", "").strip().upper()
            hass.config_entries.async_update_entry(
                entry, data={**entry.data, CONF_MAC: mac}
            )

    entry.runtime_data = TwoNIntercomRuntimeData(coordinator=coordinator, api=api)

    if (
        entry.options.get(CONF_SAVE_EVENT_PICTURES, DEFAULT_SAVE_EVENT_PICTURES)
        and _get_option(entry, CONF_ENABLE_CAMERA, DEFAULT_ENABLE_CAMERA)
        and coordinator.camera_present is not False
    ):
        retention = entry.options.get(CONF_EVENT_PICTURE_RETENTION_DAYS)
        if (
            isinstance(retention, bool)
            or not isinstance(retention, (int, float))
            or not EVENT_PICTURE_RETENTION_MIN <= retention <= EVENT_PICTURE_RETENTION_MAX
            or int(retention) != retention
        ):
            _LOGGER.warning("Event pictures disabled: invalid or missing retention period")
        else:
            store = EventPictureStore(
                hass, entry, resolve_media_location(hass.config.media_dirs), int(retention)
            )
            await store.async_initialize()
            coordinator.picture_store = store
            saved_ring = await store.async_load_newest("ring")
            if saved_ring is not None and coordinator.ring_snapshot is None:
                coordinator._ring_snapshot, coordinator._ring_snapshot_time, _ = saved_ring
                coordinator._publish_event_state()
            saved_access = await store.async_load_newest("access-granted")
            if saved_access is not None and coordinator.last_access_snapshot is None:
                (
                    coordinator._last_access_snapshot,
                    coordinator._last_access_snapshot_time,
                    coordinator._last_access_media_content_id,
                ) = saved_access
                coordinator._publish_event_state()
            if store.enabled:
                entry.async_create_background_task(
                    hass, store.async_cleanup(), "2n_intercom event picture cleanup"
                )
                entry.async_on_unload(
                    async_track_time_interval(
                        hass, store.async_cleanup, EVENT_PICTURE_CLEANUP_INTERVAL
                    )
                )

    # Stop the long-poll log listener early in HA shutdown so the in-flight
    # /api/log/pull request can wind down before HA's final-writes stage,
    # otherwise the task is reported as "still running after final writes
    # shutdown stage". Wrapping in entry.async_on_unload makes the listener
    # auto-remove on entry reload so it never stacks.
    async def _async_stop_log_listener_on_shutdown(_event: Event | None = None) -> None:
        await coordinator.async_stop_log_listener()

    entry.async_on_unload(
        hass.bus.async_listen_once(
            EVENT_HOMEASSISTANT_STOP, _async_stop_log_listener_on_shutdown
        )
    )

    registry = er.async_get(hass)
    if coordinator.telephony_supported is False:
        for suffix in ("sip_registration", "call_state"):
            stale_entity = registry.async_get_entity_id(
                "sensor", DOMAIN, f"{entry.entry_id}_{suffix}"
            )
            if stale_entity:
                registry.async_remove(stale_entity)
                _LOGGER.info(
                    "Removed %s: the device reports no telephony", stale_entity
                )

    camera_present = coordinator.camera_present
    if camera_present is False:
        # The device answered that it has no camera: entities created by an
        # earlier version can never work, so drop them from the registry.
        # An unknown result (failed request) never gets here.
        for domain, unique_id in (
            ("camera", f"{entry.entry_id}_camera"),
            ("image", f"{entry.entry_id}_last_ring"),
            ("image", f"{entry.entry_id}_last_access"),
        ):
            stale_entity = registry.async_get_entity_id(domain, DOMAIN, unique_id)
            if stale_entity:
                registry.async_remove(stale_entity)
                _LOGGER.info(
                    "Removed %s: the device reports no camera", stale_entity
                )

    # Clean up even when doorbell is off and binary_sensor is not forwarded.
    legacy_doorbell = registry.async_get_entity_id(
        "binary_sensor", DOMAIN, f"{entry.entry_id}_doorbell"
    )
    if legacy_doorbell:
        registry.async_remove(legacy_doorbell)
        _LOGGER.info("Removed legacy doorbell binary sensor %s", legacy_doorbell)

    for relay_number in get_hidden_relays(entry):
        for domain in ("switch", "cover"):
            entity_id = registry.async_get_entity_id(
                domain, DOMAIN, f"{entry.entry_id}_{domain}_{relay_number}"
            )
            if entity_id:
                registry.async_remove(entity_id)
                _LOGGER.info("Removed %s: relay excluded from Home Assistant", entity_id)

    platforms = _get_platforms(entry, camera_present)
    await hass.config_entries.async_forward_entry_setups(entry, platforms)
    # Remember exactly which platforms were forwarded so unload tears down the
    # same set even if the user later changes options that would shift
    # _get_platforms() output (e.g. adding gate-type relays adds cover).
    entry.runtime_data.loaded_platforms = list(platforms)

    # Give entities a chance to register before the first log batch arrives.
    await coordinator.async_start_log_listener()

    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: TwoNIntercomConfigEntry
) -> bool:
    """Unload a config entry."""
    # Use the platform list captured at setup so we tear down exactly what was
    # forwarded; recomputing from the merged data here would lie if options
    # changed (e.g. relay_count went from 0 to 1) and try to unload platforms
    # that were never loaded.
    runtime: TwoNIntercomRuntimeData | None = getattr(entry, "runtime_data", None)
    platforms = (
        runtime.loaded_platforms if runtime and runtime.loaded_platforms
        else _get_platforms(entry)
    )
    unload_ok = await hass.config_entries.async_unload_platforms(entry, platforms)

    if unload_ok and runtime is not None:
        await runtime.coordinator.async_stop_log_listener()
        await runtime.api.async_close()
        # Clear runtime_data so services and other code that inspects it
        # cannot reach stale coordinator/API objects after teardown.
        entry.runtime_data = None  # type: ignore[assignment]  # cleared after unload

    if unload_ok:
        async_delete_basic_auth_issue(hass, entry.entry_id)
        async_delete_api_privilege_issues(hass, entry.entry_id)

    unload_result: bool = unload_ok
    return unload_result
