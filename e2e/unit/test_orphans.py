"""Offline tests for e2elib.orphans (no HA, no network).

    python3 -m unittest discover -s e2e/unit -t e2e
"""

from __future__ import annotations

import json
import unittest

from e2elib.orphans import (
    added_entities,
    make_snapshot,
    parse_snapshot,
    platform_domains,
    restored_kept,
    select_orphans,
)

ENTRY = "entry1"


def reg(entity_id: str, entry_id: str = ENTRY) -> dict:
    return {"entity_id": entity_id, "config_entry_id": entry_id, "platform": "2n_intercom"}


def state(entity_id: str, restored: bool | None = None, value: str = "unavailable") -> dict:
    attrs = {} if restored is None else {"restored": restored}
    return {"entity_id": entity_id, "state": value, "attributes": attrs}


class PlatformDomainsTest(unittest.TestCase):
    def test_py_modules_except_init(self) -> None:
        files = ["__init__.py", "api.py", "switch.py", "cover.py", "manifest.json", "translations"]
        self.assertEqual(platform_domains(files), {"api", "switch", "cover"})

    def test_accepts_paths(self) -> None:
        self.assertEqual(platform_domains(["custom_components/2n_intercom/lock.py"]), {"lock"})


class SelectOrphansTest(unittest.TestCase):
    domains = {"switch", "cover", "camera", "binary_sensor", "sensor"}

    def test_restored_entity_without_platform_is_orphan(self) -> None:
        registry = [reg("lock.2n_e2e"), reg("switch.2n_e2e_door")]
        states = {
            "lock.2n_e2e": state("lock.2n_e2e", restored=True),
            "switch.2n_e2e_door": state("switch.2n_e2e_door", value="off"),
        }
        orphans = select_orphans(registry, states, ENTRY, self.domains)
        self.assertEqual([o["entity_id"] for o in orphans], ["lock.2n_e2e"])

    def test_restored_entity_with_existing_platform_is_kept(self) -> None:
        registry = [reg("switch.2n_e2e_gone")]
        states = {"switch.2n_e2e_gone": state("switch.2n_e2e_gone", restored=True)}
        self.assertEqual(select_orphans(registry, states, ENTRY, self.domains), [])
        self.assertEqual(restored_kept(registry, states, ENTRY, self.domains), ["switch.2n_e2e_gone"])

    def test_live_entity_without_platform_is_kept(self) -> None:
        registry = [reg("lock.2n_e2e")]
        states = {"lock.2n_e2e": state("lock.2n_e2e", restored=False, value="locked")}
        self.assertEqual(select_orphans(registry, states, ENTRY, self.domains), [])

    def test_entity_without_state_is_kept(self) -> None:
        registry = [reg("lock.2n_e2e")]  # e.g. disabled entity: registry entry, no state
        self.assertEqual(select_orphans(registry, {}, ENTRY, self.domains), [])

    def test_other_config_entry_is_ignored(self) -> None:
        registry = [reg("lock.other", entry_id="entry2")]
        states = {"lock.other": state("lock.other", restored=True)}
        self.assertEqual(select_orphans(registry, states, ENTRY, self.domains), [])

    def test_restored_must_be_true_not_truthy(self) -> None:
        registry = [reg("lock.2n_e2e")]
        states = {"lock.2n_e2e": {"entity_id": "lock.2n_e2e", "attributes": {"restored": "yes"}}}
        self.assertEqual(select_orphans(registry, states, ENTRY, self.domains), [])


def uid_reg(entity_id: str, unique_id: str | None, entry_id: str = ENTRY) -> dict:
    return {**reg(entity_id, entry_id), "unique_id": unique_id}


class AddedEntitiesTest(unittest.TestCase):
    before = [uid_reg("image.2n_e2e_last_ring", "e_ring"), uid_reg("switch.2n_e2e_door", "e_1")]

    def added(self, registry: list[dict]) -> list[str]:
        snapshot = parse_snapshot(json.dumps(make_snapshot(self.before, ENTRY)), ENTRY)
        return [e["entity_id"] for e in added_entities(registry, snapshot, ENTRY)]

    def test_new_entity_of_existing_platform_is_added(self) -> None:
        new = uid_reg("image.2n_e2e_last_access", "e_access")
        self.assertEqual(self.added([*self.before, new]), ["image.2n_e2e_last_access"])

    def test_entities_in_the_snapshot_are_never_returned(self) -> None:
        self.assertEqual(self.added(self.before), [])

    def test_renamed_entity_is_not_added(self) -> None:
        self.assertEqual(self.added([uid_reg("switch.renamed", "e_1")]), [])

    def test_same_unique_id_in_another_domain_is_added(self) -> None:
        self.assertEqual(self.added([uid_reg("cover.2n_e2e_door", "e_1")]), ["cover.2n_e2e_door"])

    def test_other_config_entry_is_never_returned(self) -> None:
        self.assertEqual(self.added([uid_reg("image.other", "o_access", entry_id="entry2")]), [])

    def test_entry_that_cannot_be_identified_is_kept(self) -> None:
        self.assertEqual(self.added([uid_reg("image.no_uid", None), reg("image.no_key")]), [])

    def test_snapshot_holds_only_the_e2e_entry(self) -> None:
        other = uid_reg("image.other", "o_access", entry_id="entry2")
        self.assertEqual(
            make_snapshot([*self.before, other], ENTRY),
            {"entry_id": ENTRY, "entities": [["image", "e_ring"], ["switch", "e_1"]]},
        )


class ParseSnapshotTest(unittest.TestCase):
    def test_unreadable_snapshot_is_refused(self) -> None:
        bad = ["", '{"entry_id": "entry1", "ent', "[]", "{}", '{"entry_id": "entry1", "entities": null}',
               '{"entry_id": "entry1", "entities": ["ab"]}', '{"entry_id": "entry1", "entities": [["a", 1]]}']
        for text in bad:
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "unreadable snapshot"):
                parse_snapshot(text, ENTRY)

    def test_snapshot_of_another_entry_is_refused(self) -> None:
        text = json.dumps({"entry_id": "entry2", "entities": []})
        with self.assertRaisesRegex(ValueError, "different config entry"):
            parse_snapshot(text, ENTRY)


if __name__ == "__main__":
    unittest.main()
