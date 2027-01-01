"""Offline tests of the entity snapshot/cleanup: the script with a fake HA, the pipelines with stubs.

    python3 -m unittest discover -s e2e/unit -t e2e
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

E2E_DIR = Path(__file__).resolve().parent.parent
ENTRY = "entry1"
PATH_LITERAL = "/usr/local/bin:/usr/bin:/bin"


def load_script() -> types.ModuleType:
    """Import prune_orphans.py; its HTTP dependencies are not needed with a fake HA."""
    spec = importlib.util.spec_from_file_location(
        "prune_orphans_test", E2E_DIR / "scripts" / "prune_orphans.py"
    )
    module = importlib.util.module_from_spec(spec)
    stubs = {"requests": types.ModuleType("requests"), "websocket": types.ModuleType("websocket")}
    stubs["requests"].Response = object
    path = list(sys.path)
    sys.modules.pop("e2elib.ha", None)
    try:
        with patch.dict(sys.modules, stubs):
            spec.loader.exec_module(module)
    finally:
        sys.path[:] = path
        sys.modules.pop("e2elib.ha", None)
    return module


def ent(entity_id: str, unique_id: str, entry_id: str = ENTRY) -> dict:
    return {"entity_id": entity_id, "unique_id": unique_id, "config_entry_id": entry_id}


class FakeHA:
    def __init__(self) -> None:
        self.up = True
        self.config_entries = [{"entry_id": ENTRY, "state": "loaded"}]
        self.registry = [ent("image.ring", "ring"), ent("switch.door", "door")]
        self.removed: list[str] = []
        self.fail_on: str | None = None

    def is_up(self) -> bool:
        return self.up

    def entries(self) -> list[dict]:
        return self.config_entries

    def entity_registry(self) -> list[dict]:
        return list(self.registry)

    def ws(self, msg: dict) -> None:
        assert msg["type"] == "config/entity_registry/remove"
        if msg["entity_id"] == self.fail_on:
            raise RuntimeError("refused")
        self.removed.append(msg["entity_id"])


class ScriptTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.snapshot = Path(tmp.name) / "before.json"
        self.out = Path(tmp.name) / "removed.json"
        self.module = load_script()
        self.ha = FakeHA()
        self.module.HA = lambda *_args: self.ha
        self.url = "http://127.0.0.1:8124"
        self.module.env = types.SimpleNamespace(
            load=lambda: {"HA_URL": self.url, "HA_TOKEN": "t"},
            assert_staging_url=self.module.env.assert_staging_url,
        )

    def run_script(self, *args: object) -> tuple[int, str]:
        log = io.StringIO()
        with patch.object(sys, "argv", ["prune_orphans.py", *map(str, args)]), \
                contextlib.redirect_stdout(log):
            rc = self.module.main()
        return rc, log.getvalue()

    def remove_added(self) -> tuple[int, str]:
        return self.run_script("--remove-added", self.snapshot, "--out", self.out, "--wait", 0)

    def test_removes_only_what_the_run_added_and_reports_it(self) -> None:
        self.assertEqual(self.run_script("--snapshot", self.snapshot)[0], 0)
        self.assertEqual(self.ha.removed, [])
        self.ha.registry += [ent("image.access", "access"), ent("image.other", "x", "entry2")]
        rc, log = self.remove_added()
        self.assertEqual((rc, self.ha.removed), (0, ["image.access"]))
        self.assertEqual(json.loads(self.out.read_text()), {"removed": ["image.access"]})
        self.assertIn("removed image.access", log)

    def test_unusable_snapshot_removes_nothing_and_logs_why(self) -> None:
        self.ha.registry.append(ent("image.access", "access"))
        cases = {
            None: "no usable snapshot",
            "{": "unreadable snapshot",
            json.dumps({"entry_id": "entry2", "entities": []}): "different config entry",
        }
        for text, reason in cases.items():
            with self.subTest(reason=reason):
                self.snapshot.unlink(missing_ok=True)
                if text is not None:
                    self.snapshot.write_text(text)
                rc, log = self.remove_added()
                self.assertEqual((rc, self.ha.removed), (1, []))
                self.assertIn(reason, log)
                self.assertIn(reason, json.loads(self.out.read_text())["error"])

    def test_no_snapshot_when_ha_is_down_or_entry_is_not_unique(self) -> None:
        self.ha.up = False
        rc, log = self.run_script("--snapshot", self.snapshot)
        self.assertEqual((rc, self.snapshot.exists()), (1, False))
        self.assertIn("does not answer", log)
        self.ha.up = True
        self.ha.config_entries = self.ha.config_entries * 2
        rc, log = self.run_script("--snapshot", self.snapshot)
        self.assertEqual((rc, self.snapshot.exists()), (1, False))
        self.assertIn("exactly one", log)

    def test_cleanup_needs_exactly_one_entry(self) -> None:
        self.run_script("--snapshot", self.snapshot)
        self.ha.registry.append(ent("image.access", "access"))
        self.ha.config_entries = []
        self.assertEqual(self.remove_added()[0], 1)
        self.assertEqual(self.ha.removed, [])

    def test_one_failed_removal_does_not_stop_the_others(self) -> None:
        self.run_script("--snapshot", self.snapshot)
        self.ha.registry += [ent("image.a", "a"), ent("image.b", "b")]
        self.ha.fail_on = "image.a"
        self.assertEqual(self.remove_added()[0], 1)
        report = json.loads(self.out.read_text())
        self.assertEqual(report["removed"], ["image.b"])
        self.assertIn("image.a", report["error"])

    def test_production_url_is_refused(self) -> None:
        self.url = "http://127.0.0.1:8123"
        for args in (("--snapshot", self.snapshot), ("--remove-added", self.snapshot)):
            self.snapshot.write_text("{}")
            with self.subTest(args=args), self.assertRaises(SystemExit):
                self.run_script(*args)


class PipelineTest(unittest.TestCase):
    """Run the real shell scripts with stubbed python, staging and git; check the order of steps."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(os.path.realpath(tmp.name))
        self.log = self.tmp / "calls.log"
        self.bin = self.tmp / "bin"
        self.bin.mkdir()

    def script(self, path: Path, body: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"#!/bin/bash\n{body}\n")
        path.chmod(0o755)

    def python_stub(self, path: Path, pytest_rc: int, script_rc: int) -> None:
        self.script(path, f'''case "$*" in
  *--snapshot*) echo snapshot >> "{self.log}"; exit {script_rc} ;;
  *--remove-added*) echo cleanup >> "{self.log}"; exit {script_rc} ;;
  *prune_orphans.py*) echo prune >> "{self.log}" ;;
  *pytest*) echo tests >> "{self.log}"; exit {pytest_rc} ;;
esac''')

    def calls(self) -> list[str]:
        return self.log.read_text().split()

    def run_ci(self, pytest_rc: int, script_rc: int = 0) -> int:
        """e2e/ci/pr-e2e.sh with its fixed system paths pointed to the temp dir."""
        self.log.unlink(missing_ok=True)
        home = self.tmp / "ci"
        self.python_stub(home / "venv/bin/python", pytest_rc, script_rc)
        conf = self.tmp / "staging.conf"
        conf.write_text(f"STAGING_USER=nobody\nCI_HOME={home}\nE2E_ENV={self.tmp}/e2e.env\n")
        self.script(self.bin / "sudo", f'echo "$5" >> "{self.log}"')
        self.script(self.bin / "git", 'case "$1" in init) mkdir -p "$3/e2e" ;; esac')
        self.script(self.bin / "timeout", 'shift; exec "$@"')  # not on macOS
        text = (E2E_DIR / "ci/pr-e2e.sh").read_text()
        for old, new in (("/etc/ha2n-ci/staging.conf", str(conf)),
                         (PATH_LITERAL, f"{self.bin}:{PATH_LITERAL}")):
            self.assertIn(old, text)
            text = text.replace(old, new)
        script = self.tmp / "pr-e2e.sh"
        script.write_text(text)
        return subprocess.run(
            ["bash", str(script), "a" * 40], capture_output=True, check=False,
            env={"PATH": os.environ["PATH"], "E2E_SETTLE_SECONDS": "0"},
        ).returncode

    def run_local(self, *args: str, pytest_rc: int = 0, script_rc: int = 0) -> int:
        """e2e/run.sh in a copy of the tree with stubbed helpers."""
        self.log.unlink(missing_ok=True)
        e2e = self.tmp / "repo/e2e"
        (e2e / "scripts").mkdir(parents=True, exist_ok=True)
        shutil.copy(E2E_DIR / "run.sh", e2e / "run.sh")
        (e2e / "scripts/pi.sh").write_text("pi() { :; }\n")
        (e2e / "scripts/lock.sh").write_text(
            f'staging_lock() {{ echo lock >> "{self.log}"; }}\n'
            f'staging_unlock() {{ echo unlock >> "{self.log}"; }}\n'
        )
        self.script(e2e / "scripts/deploy.sh", f'echo deploy >> "{self.log}"')
        self.python_stub(e2e / ".venv/bin/python", pytest_rc, script_rc)
        return subprocess.run(
            ["bash", str(e2e / "run.sh"), "--no-agent", *args], capture_output=True, check=False,
            env={"PATH": os.environ["PATH"], "E2E_SETTLE_SECONDS": "0"},
        ).returncode

    def test_ci_order_also_when_the_tests_fail(self) -> None:
        for pytest_rc in (0, 1):
            with self.subTest(pytest_rc=pytest_rc):
                self.assertEqual(self.run_ci(pytest_rc), pytest_rc)
                steps = [c for c in self.calls() if c != "logs"]  # fetched in the background
                self.assertEqual(
                    steps, ["lock", "snapshot", "deploy", "prune", "tests", "cleanup", "unlock"]
                )

    def test_ci_result_does_not_depend_on_the_cleanup(self) -> None:
        # exit 2 = argparse of a branch whose prune_orphans.py does not know the options
        for script_rc in (1, 2):
            for pytest_rc in (0, 1):
                with self.subTest(script_rc=script_rc, pytest_rc=pytest_rc):
                    self.assertEqual(self.run_ci(pytest_rc, script_rc), pytest_rc)
                    self.assertIn("tests", self.calls())

    def test_local_order_also_when_the_tests_fail(self) -> None:
        for args in ((), ("--worktree",), ("--ref", "origin/some-branch")):
            for pytest_rc in (0, 1):
                with self.subTest(args=args, pytest_rc=pytest_rc):
                    self.assertEqual(self.run_local(*args, pytest_rc=pytest_rc), pytest_rc)
                    self.assertEqual(
                        self.calls()[:7],
                        ["lock", "snapshot", "deploy", "prune", "tests", "cleanup", "unlock"],
                    )

    def test_local_origin_main_keeps_its_entities(self) -> None:
        self.assertEqual(self.run_local("--ref", "origin/main"), 0)
        self.assertEqual(self.calls()[:5], ["lock", "deploy", "prune", "tests", "unlock"])

    def test_local_result_does_not_depend_on_the_cleanup(self) -> None:
        for pytest_rc in (0, 1):
            with self.subTest(pytest_rc=pytest_rc):
                self.assertEqual(self.run_local(pytest_rc=pytest_rc, script_rc=1), pytest_rc)
                self.assertIn("tests", self.calls())


if __name__ == "__main__":
    unittest.main()
