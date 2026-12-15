"""Lifecycle: reloading the entry must bring everything back without errors."""

from __future__ import annotations

from test_00_setup import integration_errors


def test_reload_entry(ha, entry, registry, twon):
    errors_before = len(integration_errors(ha))
    device_events = set(twon.log_caps())
    diagnostics_path = f"/api/diagnostics/config_entry/{entry['entry_id']}"

    def log_channel():
        return ha.get_json(diagnostics_path)["data"]["access_control"]

    ha.wait_for(
        lambda: log_channel()["successful_log_pulls"] > 0,
        timeout=60, what="successful log pull before reload",
    )

    ha.reload_entry(entry["entry_id"])
    ha.wait_for(
        lambda: next((e for e in ha.entries() if e["entry_id"] == entry["entry_id"]), {}).get("state") == "loaded",
        timeout=60, what="entry loaded after reload",
    )
    enabled = [e["entity_id"] for e in registry if not e.get("disabled_by")]
    ha.wait_for(
        lambda: all(ha.state(eid)["state"] != "unavailable" for eid in enabled),
        timeout=60, what="entities available after reload",
    )
    first_pull = ha.wait_for(
        lambda: log_channel()["successful_log_pulls"],
        timeout=60, what="successful log pull after reload",
    )
    # A quiet device may send an empty batch. Require successful pulls to keep
    # advancing; a successful subscribe alone doesn't exercise the log channel.
    ha.wait_for(
        lambda: log_channel()["successful_log_pulls"] > first_pull,
        timeout=15, what="continued log pulls after reload",
    )
    subscribed_events = set(log_channel()["subscribed_events"])
    assert subscribed_events and subscribed_events <= device_events
    assert all(ha.state(eid)["state"] != "unavailable" for eid in enabled)
    assert len(integration_errors(ha)) == errors_before, "reload produced new integration errors"
