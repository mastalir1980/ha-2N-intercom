#!/usr/bin/env python3
"""Remove entity-registry entries left behind by a branch's deploy (staging only).

Default mode: run after deploy + HA restart, before pytest. Removes entries of the e2e 2N config entry
that HA restored (`restored: true`) and whose domain has no platform module in the
deployed code. Restored entities of an existing platform are kept, so a real regression
still fails `test_entities_available`.

    prune_orphans.py (--ref <git-ref> | --worktree) [--out <file.json>] [--wait <seconds>]

The run also removes the entities it added itself, so they do not fail the next branch:

    prune_orphans.py --snapshot <file.json>        before the deploy: save what the entry has
    prune_orphans.py --remove-added <file.json> [--out <file.json>] [--wait <seconds>]
                                                   after the tests: remove what is not in the file

Without a usable snapshot nothing is removed.

Exit code: 0 ok (also when nothing was removed), 1 HA/git error or no usable snapshot
(details in the output and the JSON).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from e2elib import env  # noqa: E402
from e2elib.ha import HA  # noqa: E402
from e2elib.orphans import (  # noqa: E402
    added_entities,
    make_snapshot,
    parse_snapshot,
    platform_domains,
    restored_kept,
    select_orphans,
)

REPO_DIR = env.E2E_DIR.parent
COMPONENT = "custom_components/2n_intercom"


def deployed_files(ref: str | None, worktree: bool) -> list[str]:
    if worktree:
        return [p.name for p in (REPO_DIR / COMPONENT).iterdir() if p.is_file()]
    out = subprocess.run(
        ["git", "-C", str(REPO_DIR), "ls-tree", "--name-only", f"{ref}:{COMPONENT}"],
        check=True, capture_output=True, text=True,
    )
    return out.stdout.split()


def wait_loaded(ha: HA, timeout: float) -> list[dict]:
    deadline = time.monotonic() + timeout
    entries = ha.entries()
    while time.monotonic() < deadline:
        if entries and all(e.get("state") == "loaded" for e in entries):
            return entries
        time.sleep(3)
        entries = ha.entries()
    return entries


def staging_ha() -> HA:
    cfg = env.load()
    env.assert_staging_url(cfg["HA_URL"])
    return HA(cfg["HA_URL"], cfg.get("HA_TOKEN"))


def remove_entity(ha: HA, entity_id: str) -> None:
    ha.ws({"type": "config/entity_registry/remove", "entity_id": entity_id})


def prune(ref: str | None, worktree: bool, wait: float) -> dict:
    ha = staging_ha()
    result: dict = {"source": "worktree" if worktree else ref, "pruned": []}

    domains = platform_domains(deployed_files(ref, worktree))
    result["platform_domains"] = sorted(domains)

    entries = wait_loaded(ha, wait)
    if len(entries) != 1:
        result["skipped"] = f"expected exactly one 2N config entry on staging, got {len(entries)}"
        return result
    entry = entries[0]
    result["entry_id"] = entry["entry_id"]
    result["entry_state"] = entry.get("state")
    if entry.get("state") != "loaded":
        print(f"[prune] warning: 2N entry is {entry.get('state')!r}, not 'loaded' after {wait:.0f}s")

    registry = ha.entity_registry()
    states = {s["entity_id"]: s for s in ha.get_json("/api/states")}
    for ent in select_orphans(registry, states, entry["entry_id"], domains):
        remove_entity(ha, ent["entity_id"])
        result["pruned"].append(ent["entity_id"])
        print(f"[prune] removed orphaned {ent['entity_id']} (no {ent['entity_id'].split('.', 1)[0]}.py deployed)")
    result["restored_kept"] = restored_kept(registry, states, entry["entry_id"], domains)
    return result


def write_json(path: Path | None, data: dict) -> None:
    if path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2))


def take_snapshot(path: Path) -> int:
    """Save the entities of the 2N entry; on any problem write no file and return 1."""
    try:
        ha = staging_ha()
        if not ha.is_up():
            raise RuntimeError("staging HA does not answer (stopped?)")
        entries = ha.entries()
        if len(entries) != 1:
            raise RuntimeError(f"expected exactly one 2N config entry on staging, got {len(entries)}")
        snapshot = make_snapshot(ha.entity_registry(), entries[0]["entry_id"])
        write_json(path, snapshot)
    except Exception as err:  # noqa: BLE001 — must never abort the pipeline; logged
        print(f"[snapshot] warning: no snapshot, entities added by this run will stay: {err}")
        return 1
    print(f"[snapshot] {len(snapshot['entities'])} entities before the deploy")
    return 0


def remove_added(path: Path, out: Path | None, wait: float) -> int:
    """Remove the entities of the 2N entry that are not in the snapshot."""
    result: dict = {"removed": []}
    errors: list[str] = []
    try:
        # Read the file first: without a snapshot there is no reason to wait for HA.
        try:
            text = path.read_text()
        except (OSError, ValueError) as err:
            raise RuntimeError(f"no usable snapshot, nothing is removed: {err}") from err
        ha = staging_ha()
        entries = wait_loaded(ha, wait)
        if len(entries) != 1:
            raise RuntimeError(f"expected exactly one 2N config entry on staging, got {len(entries)}")
        entry_id = entries[0]["entry_id"]
        snapshot = parse_snapshot(text, entry_id)
        for ent in added_entities(ha.entity_registry(), snapshot, entry_id):
            entity_id = ent["entity_id"]
            try:
                remove_entity(ha, entity_id)
            except Exception as err:  # noqa: BLE001 — one failure must not keep the others
                errors.append(f"{entity_id}: {err}")
                continue
            result["removed"].append(entity_id)
            print(f"[cleanup] removed {entity_id} (added by this run)")
    except Exception as err:  # noqa: BLE001 — must never abort the pipeline; logged + in JSON
        errors.append(str(err))
    if errors:
        result["error"] = "; ".join(errors)
        print(f"[cleanup] error: {result['error']}")
    print(f"[cleanup] removed: {result['removed'] or 'nothing'}")
    write_json(out, result)
    return 1 if errors else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--ref", help="git ref that was deployed")
    src.add_argument("--worktree", action="store_true", help="the working tree was deployed")
    src.add_argument("--snapshot", type=Path, metavar="FILE", help="save the current entities, remove nothing")
    src.add_argument("--remove-added", type=Path, metavar="FILE", help="remove entities missing in this snapshot")
    ap.add_argument("--out", type=Path, help="write the result as JSON here")
    ap.add_argument("--wait", type=float, default=120, help="seconds to wait for the entry to load")
    args = ap.parse_args()

    if args.snapshot:
        return take_snapshot(args.snapshot)
    if args.remove_added:
        return remove_added(args.remove_added, args.out, args.wait)

    rc = 0
    try:
        result = prune(args.ref, args.worktree, args.wait)
    except Exception as err:  # noqa: BLE001 — pruning must never abort the pipeline; logged + in JSON
        result = {"source": "worktree" if args.worktree else args.ref, "pruned": [], "error": str(err)}
        print(f"[prune] error: {err}")
        rc = 1
    if not result.get("error"):
        print(f"[prune] pruned: {result['pruned'] or 'nothing'}")
        if result.get("skipped"):
            print(f"[prune] skipped: {result['skipped']}")
    write_json(args.out, result)
    return rc


if __name__ == "__main__":
    sys.exit(main())
