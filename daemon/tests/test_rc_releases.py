"""Tests for -rc pre-release handling in mudos-update and builds/release.sh."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import subprocess
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
MUDOS_UPDATE = REPO / "system/lib/mudos-update"
RELEASE_SH = REPO / "builds/release.sh"


def _load_mudos_update():
    loader = importlib.machinery.SourceFileLoader("mudos_update_rc_test", str(MUDOS_UPDATE))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _rel(tag: str, *, pre: bool, published: str = "2026-12-29T00:00:00Z", target: str = "main") -> dict:
    return {
        "tag_name": tag,
        "prerelease": pre,
        "draft": False,
        "target_commitish": target,
        "published_at": published,
        "name": f"Mudos {tag}",
        "html_url": f"https://example.invalid/{tag}",
        "body": "",
        "assets": [],
    }


class MudosUpdateRcTests(unittest.TestCase):
    def setUp(self):
        self.mod = _load_mudos_update()

    def test_release_order_ranks_dev_below_rc_below_stable(self):
        ts = "2026-12-29T00:00:00Z"
        items = [
            _rel("v1.0.0", pre=False, published=ts),
            _rel("v1.0.0-rc.2", pre=True, published=ts),
            _rel("v1.0.0-dev.9", pre=True, published=ts, target="dev"),
            _rel("v1.0.0-rc.1", pre=True, published=ts),
        ]
        ordered = [r["tag_name"] for r in sorted(items, key=self.mod.release_order)]
        self.assertEqual(ordered, ["v1.0.0-dev.9", "v1.0.0-rc.1", "v1.0.0-rc.2", "v1.0.0"])

    def test_matches_channel_rules(self):
        dev = _rel("v2026.12.29-dev.1", pre=True, target="dev")
        rc = _rel("v2026.12.29-rc.1", pre=True, target="main")
        stable = _rel("v2026.12.29", pre=False, target="main")

        self.assertTrue(self.mod.matches(dev, "dev"))
        self.assertTrue(self.mod.matches(rc, "dev"))
        self.assertTrue(self.mod.matches(stable, "dev"))

        self.assertFalse(self.mod.matches(dev, "main", allow_rc=False))
        self.assertFalse(self.mod.matches(dev, "main", allow_rc=True))
        self.assertFalse(self.mod.matches(rc, "main", allow_rc=False))
        self.assertTrue(self.mod.matches(rc, "main", allow_rc=True))
        self.assertTrue(self.mod.matches(stable, "main", allow_rc=False))

    def test_offered_upgrades_rc_to_rc_and_stable_then_ignores_future_rc(self):
        def fake_get_factory(rels, commits, compare_status="ahead"):
            def fake_get(url: str):
                if "/releases?" in url:
                    return rels
                if "/commits/" in url:
                    tag = url.rsplit("/", 1)[1]
                    return {"sha": commits[tag]}
                if "/compare/" in url:
                    return {"status": compare_status}
                raise AssertionError(url)
            return fake_get

        commits = {
            "v2026.12.29-rc.1": "1" * 40,
            "v2026.12.29-rc.2": "2" * 40,
            "v2026.12.30": "3" * 40,
            "v2027.01.05-rc.1": "4" * 40,
            "v2027.01.06-dev.1": "5" * 40,
        }

        # Before any stable release exists, main offers RC1 (never dev).
        rels_pre = [
            _rel("v2026.12.29-rc.1", pre=True, published="2026-12-29T01:00:00Z"),
            _rel("v2027.01.06-dev.1", pre=True, published="2026-12-29T02:00:00Z", target="dev"),
        ]
        with mock.patch.object(self.mod, "_get", fake_get_factory(rels_pre, commits)):
            offer = self.mod.offered("main", {"tag": "v2026.12.28-dev.1", "commit": "0" * 40})
        self.assertEqual(offer["tag"], "v2026.12.29-rc.1")

        # On RC1, main upgrades to RC2 even after a stable exists? Test RC1 -> stable and stable -> ignores future RC.
        rels_with_rc2 = [
            _rel("v2026.12.29-rc.1", pre=True, published="2026-12-29T01:00:00Z"),
            _rel("v2026.12.29-rc.2", pre=True, published="2026-12-29T03:00:00Z"),
        ]
        with mock.patch.object(self.mod, "_get", fake_get_factory(rels_with_rc2, commits)):
            offer = self.mod.offered("main", {"tag": "v2026.12.29-rc.1", "commit": "1" * 40})
        self.assertEqual(offer["tag"], "v2026.12.29-rc.2")

        rels_stable = [
            _rel("v2026.12.29-rc.1", pre=True, published="2026-12-29T01:00:00Z"),
            _rel("v2026.12.30", pre=False, published="2026-12-30T01:00:00Z"),
        ]
        with mock.patch.object(self.mod, "_get", fake_get_factory(rels_stable, commits)):
            offer = self.mod.offered("main", {"tag": "v2026.12.29-rc.1", "commit": "1" * 40})
        self.assertEqual(offer["tag"], "v2026.12.30")

        # Once on stable, main ignores future -rc and -dev pre-releases.
        rels_future_rc = [
            _rel("v2026.12.30", pre=False, published="2026-12-30T01:00:00Z"),
            _rel("v2027.01.05-rc.1", pre=True, published="2027-01-05T01:00:00Z"),
            _rel("v2027.01.06-dev.1", pre=True, published="2027-01-06T01:00:00Z", target="dev"),
        ]
        with mock.patch.object(self.mod, "_get", fake_get_factory(rels_future_rc, commits)):
            offer = self.mod.offered("main", {"tag": "v2026.12.30", "commit": "3" * 40})
        self.assertIsNone(offer)


class ReleaseShTagValidationTests(unittest.TestCase):
    def _run(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["bash", str(RELEASE_SH), *args], check=False, capture_output=True, text=True, timeout=15)

    def test_rejects_stable_on_dev_and_rc(self):
        r_dev = self._run("v2026.12.29-dev.1", "--stable")
        self.assertEqual(r_dev.returncode, 2)
        self.assertIn("-dev or -rc", r_dev.stderr)
        r_rc = self._run("v2026.12.29-rc.1", "--stable")
        self.assertEqual(r_rc.returncode, 2)
        self.assertIn("-dev or -rc", r_rc.stderr)

    def test_requires_stable_on_full_tag(self):
        r = self._run("v2026.12.29")
        self.assertEqual(r.returncode, 2)
        self.assertIn("pass --stable", r.stderr)

    def test_accepts_rc_without_stable_past_arg_validation(self):
        r = self._run("v2026.12.29-rc.1", "--source-only")
        # Passes arg validation (fails only later if no signing key or missing assets, never rc=2 usage error).
        self.assertNotEqual(r.returncode, 2, r.stderr)


if __name__ == "__main__":
    unittest.main()
