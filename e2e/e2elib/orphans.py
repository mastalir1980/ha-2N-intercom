"""Detect entity-registry entries orphaned by a previous deploy of a different branch.

Staging HA is shared by all branches. When a branch with an extra platform (e.g. `lock.py`)
was deployed, its entities stay in the registry after the next deploy and HA restores them
as `unavailable` with `restored: true`. Such an entry is an orphan only when the deployed
code has no platform module for its domain at all — restored entities of a platform that
still exists are a real regression and must stay visible to the tests.

A leftover of an existing platform cannot be told from a regression afterwards, so a run also
cleans up after itself: it snapshots the registry before its deploy and removes the entries
that were not there (`added_entities`) when its tests are done.

Pure functions, no third-party imports, so they are unit-testable offline.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Any

NON_PLATFORM_MODULES = {"__init__"}

# (domain, unique ID): stable when an entity is renamed, unlike the entity ID.
EntityKey = tuple[str, str]


def platform_domains(file_names: Iterable[str]) -> set[str]:
    """Return entity domains that have a `<domain>.py` module in the integration dir."""
    out: set[str] = set()
    for name in file_names:
        base = name.rsplit("/", 1)[-1]
        if base.endswith(".py"):
            stem = base[:-3]
            if stem and stem not in NON_PLATFORM_MODULES:
                out.add(stem)
    return out


def select_orphans(
    registry: Iterable[dict[str, Any]],
    states: dict[str, dict[str, Any]],
    entry_id: str,
    domains: set[str],
) -> list[dict[str, Any]]:
    """Registry entries of `entry_id` that HA restored and whose domain has no platform."""
    orphans: list[dict[str, Any]] = []
    for ent in registry:
        if ent.get("config_entry_id") != entry_id:
            continue
        entity_id = ent.get("entity_id") or ""
        domain = entity_id.split(".", 1)[0]
        if not domain or domain in domains:
            continue
        state = states.get(entity_id)
        if not state or (state.get("attributes") or {}).get("restored") is not True:
            continue
        orphans.append(ent)
    return orphans


def restored_kept(
    registry: Iterable[dict[str, Any]],
    states: dict[str, dict[str, Any]],
    entry_id: str,
    domains: set[str],
) -> list[str]:
    """Restored entities of `entry_id` that are kept because their platform exists."""
    return [
        ent["entity_id"]
        for ent in registry
        if ent.get("config_entry_id") == entry_id
        and (ent.get("entity_id") or "").split(".", 1)[0] in domains
        and ((states.get(ent["entity_id"]) or {}).get("attributes") or {}).get("restored") is True
    ]


def entity_key(ent: dict[str, Any]) -> EntityKey | None:
    """Identity of a registry entry, or None when it has no usable domain or unique ID."""
    domain = (ent.get("entity_id") or "").split(".", 1)[0]
    unique_id = ent.get("unique_id")
    if not domain or not isinstance(unique_id, str) or not unique_id:
        return None
    return domain, unique_id


def make_snapshot(registry: Iterable[dict[str, Any]], entry_id: str) -> dict[str, Any]:
    """JSON-serialisable list of the entities `entry_id` has now."""
    keys = {entity_key(ent) for ent in registry if ent.get("config_entry_id") == entry_id}
    return {"entry_id": entry_id, "entities": sorted(list(key) for key in keys if key)}


def parse_snapshot(text: str, entry_id: str) -> set[EntityKey]:
    """Read a snapshot of `entry_id`; ValueError with the reason when it cannot be used."""
    try:
        data = json.loads(text)
    except ValueError as err:
        raise ValueError(f"unreadable snapshot: {err}") from err
    entities = data.get("entities") if isinstance(data, dict) else None
    if not isinstance(entities, list) or not all(
        isinstance(key, list) and len(key) == 2 and all(isinstance(part, str) for part in key)
        for key in entities
    ):
        raise ValueError("unreadable snapshot: unexpected content")
    if data.get("entry_id") != entry_id:
        raise ValueError("the snapshot is from a different config entry")
    return {(domain, unique_id) for domain, unique_id in entities}


def added_entities(
    registry: Iterable[dict[str, Any]], snapshot: set[EntityKey], entry_id: str
) -> list[dict[str, Any]]:
    """Registry entries of `entry_id` that are not in the snapshot taken before the deploy.

    `created_at` is no substitute for the snapshot: HA restores the original value when a
    removed entity is created again.
    """
    added: list[dict[str, Any]] = []
    for ent in registry:
        if ent.get("config_entry_id") != entry_id:
            continue
        key = entity_key(ent)
        if key is not None and key not in snapshot:
            added.append(ent)
    return added
