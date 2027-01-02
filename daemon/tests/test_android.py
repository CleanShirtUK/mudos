"""Exercise the provider with only fake commands on PATH."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from mudosd import procutil
from mudosd.__main__ import build_providers
from mudosd.providers.android import AndroidProvider, classify_android_app
from mudosd.providers.base import ProviderError
from mudosd.rpc import RpcError

FAKE = r"""
import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]
with Path(__file__).with_name("calls").open("a") as log:
    print(json.dumps([Path(sys.argv[0]).name, *args]), file=log)
if args == ["app", "list"]:
    print(os.environ["APPS"])
elif args == ["status"]:
    print("Session:\tRUNNING")
    print("IP address:\t" + os.environ["ADDRESS"])
print(os.environ.get("DIAGNOSTIC", ""), file=sys.stderr)
sys.exit(int(os.environ.get("EXIT_CODE", "0")))
"""


class AndroidTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name in ("waydroid", "adb"):
            tool = self.root / name
            tool.write_text(f"#!{sys.executable}\n" + FAKE)
            tool.chmod(0o700)
        self.calls = self.root / "calls"
        self.calls.touch()
        self.enterContext(patch.dict(os.environ, PATH=str(self.root), ADDRESS="192.168.240.112",
                                     APPS="Name: A: Game\npackageName: org.demo.one\ncategories:\n"
                                          "\tandroid.intent.category.LAUNCHER\n"
                                          "Name: Two\npackageName: org.demo.two"))
        self.ctx = Mock(mode="console", profile="pc")
        self.ctx.paths.data = self.root
        self.ctx.paths.provider_config.return_value = self.root / "cfg"
        self.ctx.library.refresh_provider = AsyncMock()
        self.ctx.db.setting.return_value = True
        self.provider = AndroidProvider(self.ctx)

    def commands(self):
        return [json.loads(line) for line in self.calls.read_text().splitlines()]

    def test_registration(self):
        settings = {}
        self.ctx.db.setting.side_effect = settings.get
        self.ctx.db.games.return_value = []
        before = [p.id for p in build_providers(self.ctx)]
        self.assertNotIn("android", before)
        settings["android_enabled"] = True
        self.assertEqual([p.id for p in build_providers(self.ctx)], before + ["android"])
        settings["android_enabled"] = False
        self.ctx.db.games.return_value = [{"key": "org.demo.one"}]
        self.assertEqual([p.id for p in build_providers(self.ctx)], before)
        self.ctx.db.sync_provider.assert_called_once_with("android", [])
        self.assertEqual(self.commands(), [])

    async def test_off_blocks_direct_calls(self):
        self.ctx.db.setting.return_value = "false"
        self.assertFalse((await self.provider.available())[0])
        game = {"key": "org.demo.one"}
        apk = self.root / "demo.apk"
        apk.touch()
        for method, args in ((self.provider.catalogue, ()), (self.provider.launch, (game,)),
                             (self.provider.stop, (game,)), (self.provider.install_apk, (apk,))):
            with self.assertRaises(ProviderError):
                await method(*args)
        self.assertEqual(self.commands(), [])

    async def test_app_lifecycle(self):
        apps = await self.provider.catalogue()
        self.assertEqual([(a["key"], a["title"]) for a in apps],
                         [("org.demo.one", "A: Game"), ("org.demo.two", "Two")])
        self.assertTrue(all(a["installed"] and a["platform"] == "android" for a in apps))
        spec = await self.provider.launch(apps[1])
        self.assertTrue(spec.detached)
        await procutil.run(spec.argv, timeout=5)
        await self.provider.stop(apps[1])
        self.assertEqual(self.commands(), [
            ["waydroid", "app", "list"],
            ["waydroid", "app", "launch", "org.demo.two"],
            ["waydroid", "status"],
            ["adb", "-s", "192.168.240.112:5555", "shell", "am", "force-stop", "org.demo.two"],
        ])

    async def test_chosen_file(self):
        apk = self.root / "my game; test.apk"
        apk.touch()
        await self.provider.install_apk(apk)
        for bad in (self.root / "missing.apk", self.root, "relative.apk", self.calls):
            with self.assertRaises(ProviderError):
                await self.provider.install_apk(bad)
        self.assertEqual(self.commands(), [["waydroid", "app", "install", str(apk)]])

    async def test_invalid_package(self):
        for key in ("", "-h", "org.test;id", "org.test\nother"):
            with self.assertRaises(ProviderError):
                await self.provider.launch({"key": key})
            with self.assertRaises(ProviderError):
                await self.provider.stop({"key": key})
        self.assertEqual(self.commands(), [])

    async def test_titles_are_data(self):
        os.environ["APPS"] = ("Name: Failed: Escape\npackageName: org.demo.escape\n"
                              "Name: Escape\npackageName: org.demo.escape\n"
                              "Name: Error: Retry\npackageName: org.demo.retry")
        apps = await self.provider.catalogue()
        self.assertEqual([game["key"] for game in apps], ["org.demo.escape", "org.demo.retry"])
        self.assertEqual(apps[1]["title"], "Error: Retry")

    async def test_bad_list_does_not_replace_the_catalogue(self):
        for bad in ("unknown format", "Name: Partial", "Name: Bad\npackageName: bad;name",
                    os.environ["APPS"] + "\nName: Last"):
            os.environ["APPS"] = bad
            with self.assertRaises(ProviderError):
                await self.provider.catalogue()

    async def test_no_default_device(self):
        for address in ("UNKNOWN", "10.0.0.1", "192.168.240.1", "192.168.240.255"):
            os.environ["ADDRESS"] = address
            with self.assertRaises(ProviderError):
                await self.provider.stop({"key": "org.demo.one"})
        self.assertEqual(self.commands(), [["waydroid", "status"]] * 4)

    async def test_empty_and_failed_refresh(self):
        os.environ["APPS"] = ""
        self.assertEqual(await self.provider.catalogue(), [])
        os.environ["DIAGNOSTIC"] = "WayDroid session is stopped"
        with self.assertRaises(ProviderError):
            await self.provider.catalogue()
        os.environ["EXIT_CODE"] = "1"
        with self.assertRaises(ProviderError):
            await self.provider.catalogue()
        (self.root / "waydroid").unlink()
        self.assertFalse((await self.provider.available())[0])
        with self.assertRaises(ProviderError):
            await self.provider.catalogue()

    async def test_preflight_status_and_set_enabled(self):
        settings = {"android_enabled": True}
        self.ctx.db.setting.side_effect = settings.get
        self.ctx.db.set_setting.side_effect = settings.__setitem__
        st = self.provider.rpc_status()
        self.assertTrue(st["enabled"])
        self.assertTrue(st["waydroidInstalled"])
        self.assertIn("ready", st)
        self.ctx.db.games.return_value = []
        off = await self.provider.rpc_set_enabled(False)
        self.assertFalse(off["enabled"])
        self.assertFalse(off["ready"])
        on = await self.provider.rpc_set_enabled(True)
        self.assertTrue(on["enabled"])

    async def test_rpc_install_apk(self):
        apk = self.root / "demo.apk"
        apk.write_bytes(b"PK")
        res = await self.provider.rpc_install_apk(str(apk))
        self.assertEqual(res, {"installed": True})
        self.assertEqual(self.commands()[-1], ["waydroid", "app", "install", str(apk)])

    async def test_classification_and_rpc_apps_ordering(self):
        self.assertEqual(classify_android_app("com.discord"), (False, "Social"))
        self.assertEqual(classify_android_app("com.spotify.music"), (False, "Media"))
        self.assertEqual(classify_android_app("com.android.chrome"), (False, "Browser"))
        self.assertEqual(classify_android_app("com.termux"), (False, "Utility"))
        self.assertEqual(classify_android_app("com.supercell.clashroyale"), (True, "Game"))
        self.assertEqual(classify_android_app("org.demo.any", categories=["android.intent.category.GAME"]), (True, "Game"))

        os.environ["APPS"] = (
            "Name: Alpha Game\npackageName: com.supercell.alpha\ncategories:\n\tandroid.intent.category.LAUNCHER\n"
            "Name: Discord\npackageName: com.discord\ncategories:\n\tandroid.intent.category.LAUNCHER\n"
            "Name: Tagged Game\npackageName: org.demo.tagged\ncategories:\n\tandroid.intent.category.GAME\n"
            "Name: Chrome\npackageName: com.android.chrome\n"
        )
        res = await self.provider.rpc_apps()
        apps = res["apps"]
        self.assertEqual([(a["packageName"], a["isGame"], a["category"]) for a in apps], [
            ("com.android.chrome", False, "Browser"),
            ("com.discord", False, "Social"),
            ("com.supercell.alpha", True, "Game"),
            ("org.demo.tagged", True, "Game"),
        ])

    async def test_status_always_clear_when_waydroid_absent(self):
        (self.root / "waydroid").unlink()
        self.ctx.db.setting.return_value = False
        st = self.provider.rpc_status()
        self.assertFalse(st["waydroidInstalled"])
        self.assertFalse(st["enabled"])
        self.assertFalse(st["ready"])
        self.assertIn("not installed", st["reason"].lower())
        self.assertTrue(len(st["setupHint"]) > 10)
        listed = await self.provider.rpc_apps()
        self.assertEqual(listed["apps"], [])
        self.assertEqual(listed["status"]["waydroidInstalled"], False)

    async def test_rpc_launch_and_stop(self):
        launched = await self.provider.rpc_launch("org.demo.two")
        self.assertEqual(launched, {"launched": True, "packageName": "org.demo.two"})
        stopped = await self.provider.rpc_stop("org.demo.two")
        self.assertEqual(stopped, {"stopped": True, "packageName": "org.demo.two"})
        with self.assertRaises(RpcError):
            await self.provider.rpc_launch("bad;pkg")
        with self.assertRaises(RpcError):
            await self.provider.rpc_stop("bad;pkg")
