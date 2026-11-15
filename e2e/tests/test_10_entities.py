"""Read-only checks: HA entities mirror the real device state (safe for nightly runs)."""

from __future__ import annotations

import re
import time

import pytest

from conftest import find_by_suffix


from conftest import CFG  # noqa: E402
from e2elib import rtsp  # noqa: E402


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
    """HA has a camera and a last-ring image <-> 2N camera/caps lists a camera."""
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
    doorbells = [
        ent for ent in registry
        if ent["entity_id"].startswith("event.")
        and ha.state(ent["entity_id"])["attributes"].get("device_class") == "doorbell"
    ]
    assert len(doorbells) == 1, "the entry must have exactly one doorbell event entity"

    camera = find_by_suffix(registry, entry["entry_id"], "camera")
    assert camera is not None, "camera entity was not created"
    assert doorbell.get("device_id"), "doorbell event entity has no device"
    assert doorbell["device_id"] == camera.get("device_id"), (
        "HomeKit needs the doorbell event and camera on the same device"
    )


def _relay_entities(registry, entry_id, platform="switch"):
    pat = re.compile(rf"^{re.escape(entry_id)}_{platform}_(\d+)$")
    out = {}
    for e in registry:
        m = pat.match(e.get("unique_id", ""))
        if m:
            out[int(m.group(1))] = e
    return out


def test_relay_switch_and_cover_entities_match_device_caps(registry, entry, twon):
    device_relays = {c["switch"] for c in twon.switch_caps() if c.get("enabled")}
    relays = (entry.get("options") or {}).get(
        "relays", (entry.get("data") or {}).get("relays", []),
    )
    gate_relays = {
        relay["relay_number"] for relay in relays
        if relay.get("relay_device_type") == "gate"
    }
    for platform in ("switch", "cover"):
        expected = (
            device_relays & gate_relays
            if platform == "cover" else device_relays - gate_relays
        )
        entities = _relay_entities(registry, entry["entry_id"], platform)
        assert set(entities) == expected, (
            f"HA {platform} relays {sorted(entities)} != device {sorted(expected)}"
        )
        for entity in entities.values():
            assert entity["entity_id"].startswith(f"{platform}.")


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


def test_speaker_matches_rtsp_backchannel(ha, entry, registry):
    """HA has the speaker entity <-> the intercom's RTSP DESCRIBE offers a backchannel.

    Read-only: one DESCRIBE, no RTSP session, no sound on the intercom.
    """
    user, password = CFG.get("E2E_RTSP_USER"), CFG.get("E2E_RTSP_PASSWORD")
    if not user or not password:
        pytest.skip("E2E_RTSP_USER / E2E_RTSP_PASSWORD not set")
    cam = find_by_suffix(registry, entry["entry_id"], "camera")
    if cam is None or cam.get("disabled_by"):
        pytest.skip("camera entity not enabled")
    if not ha.state(cam["entity_id"])["attributes"].get("rtsp_available"):
        pytest.skip("the staging entry has no working RTSP credentials (options flow)")

    host = CFG["INTERCOM_HOST"].split(":")[0]
    answers: dict[str, int] = {}
    codecs: list[str] = []
    for path in rtsp.PATHS:
        status, sdp = rtsp.describe(
            host, user, password, port=int(CFG.get("E2E_RTSP_PORT") or 554), path=path
        )
        answers[path.split("?")[0]] = status
        codecs = rtsp.backchannel_codecs(sdp) if status == 200 else []
        if codecs:
            break

    speaker = find_by_suffix(registry, entry["entry_id"], "speaker")
    assert (speaker is not None) == bool(codecs), (
        f"speaker entity {'exists' if speaker else 'missing'}, "
        f"RTSP DESCRIBE -> {answers}, backchannel codecs {codecs}"
    )
    if speaker and not speaker.get("disabled_by"):
        assert ha.state(speaker["entity_id"])["state"] == "idle"


def test_camera_two_way_audio_matches_rtsp_backchannel(ha, entry, registry):
    """HA camera streams from the ONVIF media URL <-> its DESCRIBE offers a sendonly audio track.

    Read-only: one DESCRIBE, no RTSP session, no sound on the intercom. Needs the
    RTSP account in the E2E environment and the staging entry option
    "Two-way audio (live talk)" turned on.
    """
    user, password = CFG.get("E2E_RTSP_USER"), CFG.get("E2E_RTSP_PASSWORD")
    if not user or not password:
        pytest.skip("E2E_RTSP_USER / E2E_RTSP_PASSWORD not set")
    if not (entry.get("options") or {}).get("camera_two_way_audio"):
        pytest.skip("the staging entry has two-way audio turned off (options flow)")
    cam = find_by_suffix(registry, entry["entry_id"], "camera")
    if cam is None or cam.get("disabled_by"):
        pytest.skip("camera entity not enabled")
    attributes = ha.state(cam["entity_id"])["attributes"]
    if attributes.get("live_view_selected_mode") != "rtsp":
        pytest.skip("the staging camera does not use the RTSP live view")

    onvif_path = rtsp.PATHS[0]
    port = int(CFG.get("E2E_RTSP_PORT") or 554)
    host = CFG["INTERCOM_HOST"].split(":")[0]
    status, sdp = rtsp.describe(host, user, password, port=port, path=onvif_path)
    codecs = rtsp.backchannel_codecs(sdp) if status == 200 else []

    # The camera uses the ONVIF media URL exactly when the device offers the
    # backchannel there (attribute two_way_audio; unit tests tie it to stream_source()).
    assert attributes.get("two_way_audio") is bool(codecs), (
        f"camera two_way_audio={attributes.get('two_way_audio')}, "
        f"RTSP DESCRIBE of the ONVIF media URL -> {status}, backchannel codecs {codecs}"
    )
    diagnostics = ha.get_json(f"/api/diagnostics/config_entry/{entry['entry_id']}")
    probe = diagnostics["data"]["audio_backchannel"]
    if codecs:
        assert probe["probed"] and probe["url"].endswith("/" + onvif_path), probe
        assert probe["codec"] in codecs, probe
        assert user not in probe["url"] and password not in probe["url"]
