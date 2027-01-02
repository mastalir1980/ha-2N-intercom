"""Read-only checks: HA entities mirror the real device state (safe for nightly runs)."""

from __future__ import annotations

import json
import re
import time

import pytest

from conftest import find_by_suffix


def enabled(registry):
    return [e for e in registry if not e.get("disabled_by")]


def test_entities_available(ha, registry):
    assert registry, "integration created no entities"
    bad = {}
    for ent in enabled(registry):
        st = ha.state(ent["entity_id"])["state"]
        if st == "unavailable":
            bad[ent["entity_id"]] = st
    assert not bad, f"unavailable entities: {bad}"


def test_restart_button_is_registered_but_disabled(ha, entry, registry):
    """Check registration only; never enable or press the restart button."""
    restart = find_by_suffix(registry, entry["entry_id"], "restart")
    assert restart is not None, "restart button was not created"
    assert restart["entity_id"].startswith("button.")
    assert restart.get("disabled_by") == "integration"
    devices = ha.devices(entry["entry_id"])
    assert len(devices) == 1 and restart.get("device_id") == devices[0]["id"], (
        "restart button is not on the intercom device"
    )


def test_no_repair_issue_when_device_accepts_all_calls(ha, twon):
    """HA has no open Repair issue <-> the 2N API answers every polled service."""
    # Ground truth: the same read-only calls succeed for the E2E account
    # (each raises when the device refuses it).
    twon.phone_status()
    twon.switch_status()
    twon.io_status()
    twon.camera_caps()
    issues = ha.repair_issues()
    assert not issues, "open Repair issues: " + ", ".join(
        f"{i.get('issue_id')} ({i.get('translation_key')})" for i in issues
    )


def test_camera_snapshot_is_jpeg(ha, entry, registry):
    cam = find_by_suffix(registry, entry["entry_id"], "camera")
    if cam is None or cam.get("disabled_by"):
        pytest.skip("camera entity not enabled")
    r = ha.get(f"/api/camera_proxy/{cam['entity_id']}")
    assert r.status_code == 200, f"camera_proxy -> {r.status_code}"
    assert r.content[:2] == b"\xff\xd8", "snapshot is not a JPEG"
    assert len(r.content) > 5_000, f"snapshot suspiciously small ({len(r.content)} B)"


def test_camera_entities_follow_device_camera(entry, registry, twon):
    """HA has camera and snapshot entities <-> 2N camera/caps lists a camera."""
    options = entry.get("options") or {}
    if not options.get("enable_camera", (entry.get("data") or {}).get("enable_camera", True)):
        pytest.skip("camera is switched off in the entry options")
    caps = twon.camera_caps()
    device_has_camera = bool(caps.get("jpegResolution") or caps.get("sources"))
    camera = find_by_suffix(registry, entry["entry_id"], "camera")
    image = find_by_suffix(registry, entry["entry_id"], "last_ring")
    assert (camera is not None) == device_has_camera, (
        f"camera entity present={camera is not None}, device camera={device_has_camera}"
    )
    assert (image is not None) == device_has_camera, (
        f"last-ring image present={image is not None}, device camera={device_has_camera}"
    )
    access_image = find_by_suffix(registry, entry["entry_id"], "last_access")
    assert (access_image is not None) == device_has_camera, (
        f"last-access image present={access_image is not None}, device camera={device_has_camera}"
    )
    if device_has_camera:
        assert access_image["entity_id"].startswith("image.")
        assert access_image.get("device_id"), "last-access image has no device"
        assert access_image["device_id"] == camera.get("device_id")


def test_camera_stream_contains_jpeg_frames(ha, entry, registry):
    cam = find_by_suffix(registry, entry["entry_id"], "camera")
    if cam is None or cam.get("disabled_by"):
        pytest.skip("camera entity not enabled")
    payload = bytearray()
    frames = []
    deadline = time.monotonic() + 30
    with ha.get(f"/api/camera_proxy_stream/{cam['entity_id']}", stream=True) as response:
        assert response.status_code == 200, f"camera_proxy_stream -> {response.status_code}"
        assert "multipart/x-mixed-replace" in response.headers.get("Content-Type", "").lower()
        for chunk in response.iter_content(chunk_size=4096):
            payload.extend(chunk)
            frames = re.findall(rb"\xff\xd8.*?\xff\xd9", payload, flags=re.DOTALL)
            if len(frames) >= 2 or len(payload) > 5 * 1024 * 1024 or time.monotonic() > deadline:
                break
    assert len(frames) >= 2, "camera stream did not deliver two complete JPEG frames"
    assert all(len(frame) > 5_000 for frame in frames[:2]), "stream frames suspiciously small"


def test_doorbell_event_is_available_and_shares_camera_device(ha, entry, registry, twon):
    assert twon.system_info(), "intercom is not reachable through the independent API client"
    doorbell = find_by_suffix(registry, entry["entry_id"], "doorbell_event")
    assert doorbell is not None, "doorbell event entity was not created"
    assert doorbell["entity_id"].startswith("event.")
    assert not doorbell.get("disabled_by"), "doorbell event entity is disabled"
    state = ha.state(doorbell["entity_id"])
    # 'unknown' before the first ring is a valid, available event entity.
    assert state["state"] != "unavailable"
    assert state["attributes"]["device_class"] == "doorbell"
    assert state["attributes"]["event_types"] == ["ring"]
    legacy = [
        ent for ent in registry
        if ent["entity_id"].startswith("binary_sensor.")
        and ent.get("unique_id") == f"{entry['entry_id']}_doorbell"
    ]
    assert not legacy, "legacy doorbell binary sensor still exists in the entity registry"
    doorbells = []
    for ent in registry:
        entity_id = ent["entity_id"]
        if not entity_id.startswith("event."):
            continue
        if ent.get("disabled_by"):
            # Disabled entities have a registry entry but no state.
            details = ha.ws({"type": "config/entity_registry/get", "entity_id": entity_id})
            device_class = details["device_class"] or details["original_device_class"]
        else:
            device_class = ha.state(entity_id)["attributes"].get("device_class")
        if device_class == "doorbell":
            doorbells.append(entity_id)
    assert doorbells == [doorbell["entity_id"]], f"expected exactly one doorbell event: {doorbells}"

    camera = find_by_suffix(registry, entry["entry_id"], "camera")
    assert camera is not None, "camera entity was not created"
    assert doorbell.get("device_id"), "doorbell event entity has no device"
    assert doorbell["device_id"] == camera.get("device_id"), (
        "HomeKit needs the doorbell event and camera on the same device"
    )


def test_access_event_entity_follows_log_caps(ha, entry, registry, twon):
    """HA has an available access event entity iff 2N advertises access events."""
    access_log_events = {
        "CardEntered", "CodeEntered", "MobKeyEntered", "FingerEntered",
        "UserAuthenticated", "UserRejected", "AccessTaken", "AccessBlocked",
        "AccessLimited", "ApiAccessRequested",
    }
    supported = access_log_events.intersection(twon.log_caps())
    access = find_by_suffix(registry, entry["entry_id"], "access_event")
    assert (access is not None) == bool(supported), (
        f"access entity present={access is not None}, 2N access events={sorted(supported)}"
    )
    if access is not None:
        assert access["entity_id"].startswith("event.")
        assert not access.get("disabled_by"), "access event entity is disabled"
        devices = ha.devices(entry["entry_id"])
        assert len(devices) == 1 and access.get("device_id") == devices[0]["id"], (
            "access event entity is not on the intercom device"
        )
        assert ha.state(access["entity_id"])["state"] != "unavailable"


def test_security_entities_follow_log_caps(entry, registry, twon):
    """Check security entity registration without generating any events."""
    caps = set(twon.log_caps())
    entry_id = entry["entry_id"]
    # The physical input entities are independently checked against io/caps
    # and io/status by test_io_input_entities_match_device.
    io_prefix = f"{entry_id}_io_"
    has_tamper_input = any(
        entity["entity_id"].startswith("binary_sensor.")
        and entity["unique_id"].startswith(io_prefix)
        and (entity["unique_id"] == f"{io_prefix}tamper" or entity["unique_id"].endswith(".tamper"))
        for entity in registry
    )
    for event, domain, suffix in (
        ("TamperSwitchActivated", "binary_sensor", "tamper"),
        ("UnauthorizedDoorOpen", "binary_sensor", "unauthorized_door_open"),
        ("DoorOpenTooLong", "binary_sensor", "door_open_too_long"),
        ("SilentAlarm", "event", "silent_alarm"),
        ("LoginBlocked", "event", "login_blocked"),
    ):
        entity = find_by_suffix(registry, entry_id, suffix)
        expected = event in caps and (event != "TamperSwitchActivated" or not has_tamper_input)
        assert (entity is not None) == expected, (
            f"{suffix}: HA present={entity is not None}, 2N supports {event}={event in caps}, "
            f"physical tamper input={has_tamper_input}"
        )
        if entity is not None:
            assert entity["entity_id"].startswith(f"{domain}.")


def _relay_entities(registry, entry_id, platform="switch"):
    pat = re.compile(rf"^{re.escape(entry_id)}_{platform}_(\d+)$")
    out = {}
    for e in registry:
        m = pat.match(e.get("unique_id", ""))
        if m:
            out[int(m.group(1))] = e
    return out


def test_relay_switch_and_cover_entities_match_device_caps(ha, registry, entry, twon):
    entry_id = entry["entry_id"]
    saved_entry = ha.get_json(f"/api/diagnostics/config_entry/{entry_id}")["data"]["entry"]
    options = saved_entry["options"]
    enabled = {cap["switch"] for cap in twon.switch_caps() if cap.get("enabled")}
    visible = enabled - set(options.get("hidden_relays", []))
    relays = options.get("relays", saved_entry["data"].get("relays", []))
    gate_relays = {
        relay["relay_number"] for relay in relays
        if relay.get("relay_device_type") == "gate"
    }
    for platform in ("switch", "cover"):
        expected = (
            visible & gate_relays
            if platform == "cover" else visible - gate_relays
        )
        entities = _relay_entities(registry, entry_id, platform)
        assert set(entities) == expected, (
            f"HA {platform} relays {sorted(entities)} != device {sorted(expected)}"
        )
        for entity in entities.values():
            assert entity["entity_id"].startswith(f"{platform}.")


def test_doorbell_unlock_relays_resolve_on_same_device(ha, registry, entry, twon):
    """Check the blueprint's same-device lookup against real 2N relay capabilities."""
    doorbell = find_by_suffix(registry, entry["entry_id"], "doorbell_event")
    assert doorbell is not None, "doorbell event entity was not created"
    device_relays = {cap["switch"] for cap in twon.switch_caps() if cap.get("enabled")}
    relay_switches = _relay_entities(registry, entry["entry_id"])
    expected = {
        relay["entity_id"]
        for number, relay in relay_switches.items()
        if number in device_relays and not relay.get("disabled_by")
    }
    # Use the same registry lookup as the blueprint without sending a notification or switching a relay.
    doorbell_id = doorbell["entity_id"]
    device_entities = set(json.loads(ha.template(
        "{{ device_entities(device_id(" + json.dumps(doorbell_id) + "))"
        " | select('in', integration_entities('2n_intercom')) | list | to_json }}"
    )))
    assert doorbell_id in device_entities, "could not resolve the doorbell's 2N device"
    assert expected <= device_entities, f"relays not on the doorbell device: {expected - device_entities}"


def test_switch_state_matches_device(ha, registry, entry, twon):
    device = {s["switch"]: bool(s.get("active")) for s in twon.switch_status()}
    for number, ent in _relay_entities(registry, entry["entry_id"]).items():
        if ent.get("disabled_by"):
            continue
        st = ha.state(ent["entity_id"])["state"]
        assert (st == "on") == device.get(number, False), f"relay {number}: HA={st} device={device.get(number)}"


def _io_output_entities(registry, entry_id):
    prefix = f"{entry_id}_io_"
    return {
        ent["unique_id"][len(prefix):]: ent
        for ent in registry
        if ent.get("unique_id", "").startswith(prefix)
        and ent["entity_id"].startswith("switch.")
    }


def _io_port_on(port):
    return port.get("state") in (1, True, "1", "on", "true")


def test_io_output_entities_match_device(ha, registry, entry, twon):
    device = {
        port["port"]: port
        for port in twon.io_status()
        if isinstance(port, dict) and isinstance(port.get("port"), str)
    }
    outputs = {
        cap["port"]
        for cap in twon.io_caps()
        if isinstance(cap, dict)
        and cap.get("type") == "output"
        and isinstance(cap.get("port"), str)
        and cap["port"]
        and cap["port"] != "led_secured"
    }
    missing_status = outputs - set(device)
    entities = _io_output_entities(registry, entry["entry_id"])
    expected_ids = {f"{entry['entry_id']}_io_{port}" for port in outputs}
    actual_ids = {ent["unique_id"] for ent in entities.values()}
    assert actual_ids == expected_ids, (
        f"HA IO output unique IDs {sorted(actual_ids)} != device outputs {sorted(expected_ids)}; "
        f"caps outputs absent from /api/io/status: {sorted(missing_status)} "
        "(integration discovery legitimately requires both caps and status)"
    )
    assert not missing_status, (
        f"caps outputs absent from /api/io/status: {sorted(missing_status)}; "
        "integration discovery legitimately requires both caps and status"
    )
    for port, ent in entities.items():
        eid = ent["entity_id"]
        assert eid.startswith("switch."), f"physical output {port} is not a switch: {eid}"
        disabled_by = ent.get("disabled_by")
        if disabled_by is not None:
            assert disabled_by == "integration", (
                f"{eid}: disabled_by={disabled_by!r}, expected 'integration' for disabled "
                "physical outputs; a user disable does not verify the integration's default"
            )
            continue
        expected = "on" if _io_port_on(device[port]) else "off"
        state = ha.state(eid)["state"]
        assert state == expected, f"IO output {port}: HA={state} device={expected}"


@pytest.fixture
def sip_registration_sensor(ha, registry, entry):
    """Enable staging SIP diagnostics so E2E always verifies live telemetry."""
    ent = find_by_suffix(registry, entry["entry_id"], "sip_registration")
    assert ent is not None, "telephony device has no SIP registration sensor"
    disabled_by = ent.get("disabled_by")
    if disabled_by is not None:
        ha.ws({
            "type": "config/entity_registry/update",
            "entity_id": ent["entity_id"],
            "disabled_by": None,
        })
        ha.reload_entry(entry["entry_id"])
    ha.wait_for(
        lambda: ha.get(f"/api/states/{ent['entity_id']}").status_code == 200,
        timeout=90,
        what="SIP registration sensor to load",
    )
    return ent


def test_sip_registration_matches_device(ha, sip_registration_sensor, twon):
    ent = sip_registration_sensor
    all_accounts = twon.phone_status()
    accounts = [a for a in all_accounts if a.get("registrationEnabled")]
    if not all_accounts:
        expected = "unknown"
    elif not accounts:
        expected = "disabled"
    else:
        expected = "registered" if any(a.get("registered") for a in accounts) else "unregistered"
    assert ha.state(ent["entity_id"])["state"] == expected


def test_call_state_matches_device(ha, registry, entry, twon):
    """The telephony device keeps its call sensor and mirrors call/status."""
    ent = find_by_suffix(registry, entry["entry_id"], "call_state")
    assert ent is not None, "telephony device has no call state sensor"
    assert not ent.get("disabled_by"), "call state sensor is disabled"

    def matches_device():
        status = twon.call_status()
        states = [status.get("state")]
        for session in status.get("sessions") or []:
            states.append(session.get("state"))
            for call in session.get("calls") or []:
                states.append(call.get("state") or call.get("status") or call.get("callState"))
        expected = next((state for state in states if state), "idle")
        return ha.state(ent["entity_id"])["state"] == expected

    ha.wait_for(
        matches_device,
        timeout=int((entry.get("options") or {}).get("scan_interval", 60)) + 15,
        what="call state sensor to match /api/call/status",
    )


def test_io_input_entities_match_device(ha, registry, entry, twon):
    device = {
        port["port"]: port
        for port in twon.io_status()
        if isinstance(port, dict) and isinstance(port.get("port"), str)
    }
    inputs = {
        cap["port"]
        for cap in twon.io_caps()
        if isinstance(cap, dict)
        and cap.get("type") == "input"
        and isinstance(cap.get("port"), str)
        and cap["port"]
        and cap["port"] in device
    }
    entry_id = entry["entry_id"]
    expected_ids = {
        f"{entry_id}_input1" if port == "input1" else f"{entry_id}_io_{port}": port
        for port in inputs
    }
    entities = {
        ent["unique_id"]: ent
        for ent in registry
        if ent["entity_id"].startswith("binary_sensor.")
        and (
            ent.get("unique_id") == f"{entry_id}_input1"
            or ent.get("unique_id", "").startswith(f"{entry_id}_io_")
        )
    }
    assert set(entities) == set(expected_ids), (
        f"HA input unique IDs {sorted(entities)} != device inputs {sorted(expected_ids)}"
    )
    for uid, port in expected_ids.items():
        ent = entities[uid]
        assert not ent.get("disabled_by"), f"input {port} is disabled: {ent['disabled_by']}"
        expected = "on" if _io_port_on(device[port]) else "off"
        state = ha.state(ent["entity_id"])["state"]
        assert state == expected, f"IO input {port}: HA={state} device={expected}"
