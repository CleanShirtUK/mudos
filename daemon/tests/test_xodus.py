"""Tests for Xodus Xbox PC / Game Pass provider (F1)."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mudosd.context import Context
from mudosd.db import Database
from mudosd.paths import Paths
import json

from mudosd.providers.base import ProviderError
from mudosd.providers.xodus import XodusProvider, _parse_ms_product
from mudosd.rpc import RpcServer
from mudosd.runners import RunnerManager


class XodusTests(unittest.TestCase):
    def _make_ctx(self, tmp: Path) -> Context:
        paths = Paths(home=tmp / "home", runtime=tmp / "run")
        paths.ensure()
        ctx = Context(paths=paths, db=Database(paths.database), rpc=RpcServer(paths.socket))
        ctx.runners = RunnerManager(ctx)
        return ctx

    def test_parse_gdk_vs_legacy_uwp_product(self):
        gdk_prod = {
            "ProductId": "9NBLGGH42CFD",
            "LocalizedProperties": [{
                "ProductTitle": "Forza Horizon 5",
                "ShortDescription": "Open world racing",
                "Images": [{"ImagePurpose": "Poster", "Uri": "//store.example/fh5.jpg"}],
            }],
            "DisplaySkuAvailabilities": [{
                "Sku": {"Properties": {"Packages": [
                    {"PackageFormat": "MSIXVC", "MaxDownloadSizeInBytes": 120_000_000_000}
                ]}}
            }],
        }
        entry = _parse_ms_product(gdk_prod, {}, "US")
        self.assertIsNotNone(entry)
        self.assertEqual(entry["key"], "9NBLGGH42CFD")
        self.assertEqual(entry["art"]["cover"], "https://store.example/fh5.jpg")
        self.assertEqual(entry["extra"]["designation"], "GDK / MSIXVC")
        self.assertNotIn("unsupported", entry["extra"])

        uwp_prod = {
            "ProductId": "9NBLGGH4PBBM",
            "LocalizedProperties": [{"ProductTitle": "Gears of War 4"}],
            "DisplaySkuAvailabilities": [{
                "Sku": {"Properties": {"Packages": [{"PackageFormat": "EAppxBundle"}]}}
            }],
        }
        uwp_entry = _parse_ms_product(uwp_prod, {}, "US")
        self.assertEqual(uwp_entry["extra"]["designation"], "Legacy UWP")
        self.assertIn("unsupported", uwp_entry["extra"])

        ext_prod = {
            "ProductId": "9NMW7RJ8FP94",
            "LocalizedProperties": [{"ProductTitle": "Crash Bandicoot 4"}],
            "DisplaySkuAvailabilities": [{"Sku": {"Properties": {"Packages": []}}}],
        }
        ext_entry = _parse_ms_product(ext_prod, {}, "GB")
        self.assertEqual(ext_entry["extra"]["designation"], "External Launcher")
        self.assertIn("unsupported", ext_entry["extra"])

    def test_launch_prefers_proton_xo_and_xgameruntime_override(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            ctx = self._make_ctx(tmp)
            xo_dir = ctx.runners.user_compat_dir / "Proton-XO-9.0"
            (xo_dir / "files/bin").mkdir(parents=True)
            (xo_dir / "proton").write_text("#!/bin/sh\n")
            xo_wine = xo_dir / "files/bin/wine"
            xo_wine.write_text("#!/bin/sh\n")
            xo_wine.chmod(0o755)

            game_dir = tmp / "game"
            game_dir.mkdir()
            (game_dir / "Game.exe").write_bytes(b"MZ")
            (game_dir / "UnityCrashHandler64.exe").write_bytes(b"MZ")
            (game_dir / "MicrosoftGame.Config").write_text(
                '<!-- <Executable Name="Fake.exe"/> --><ExecutableList><Executable Name="Game.exe" Id="Game"/></ExecutableList>'
            )

            prov = XodusProvider(ctx)
            prov.exe = "/usr/bin/xodus-cli"
            prov._supports_materialize = True
            game = {
                "id": "xodus:9NTEST",
                "key": "9NTEST",
                "title": "Test Xbox Game",
                "install_path": str(game_dir),
                "extra": {"productId": "9NTEST", "market": "GB"},
            }
            with patch("mudosd.providers.windows.umu_id", return_value="umu-default"):
                spec = asyncio.run(prov.launch(game))
            self.assertEqual(spec.argv[:3], ["/usr/bin/xodus-cli", "run", str(game_dir)])
            wrapper_path = Path(spec.argv[3])
            self.assertTrue(wrapper_path.is_file())
            self.assertIn(str(xo_dir / "proton"), wrapper_path.read_text())
            self.assertIn("--materialize-chain", spec.argv)
            self.assertIn("--exe", spec.argv)
            self.assertEqual(spec.argv[spec.argv.index("--exe") + 1], "Game.exe")
            self.assertEqual(spec.env["PROTONPATH"], str(xo_dir))
            self.assertIn("XODUS_SOCKET", spec.env)
            self.assertNotIn("WINEDLLOVERRIDES", spec.env)

    def test_catalogue_hides_unsupported_by_default(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = self._make_ctx(Path(td))
            prov = XodusProvider(ctx)
            prov._save_auth({"signedIn": True, "gamertag": "Tester", "market": "GB", "productIds": []})
            fake_sigl = [{"id": "9NGDK"}, {"id": "9NEXT"}, {"id": "9NUWP"}]
            fake_cat = {
                "Products": [
                    {
                        "ProductId": "9NGDK",
                        "LocalizedProperties": [{"ProductTitle": "Native GDK Game"}],
                        "DisplaySkuAvailabilities": [{"Sku": {"Properties": {"Packages": [
                            {"PackageFormat": "MSIXVC", "ContentId": "11111111-1111-1111-1111-111111111111",
                             "PlatformDependencies": [{"PlatformName": "Windows.Desktop"}],
                             "MaxDownloadSizeInBytes": 500_000_000}
                        ]}}}],
                    },
                    {
                        "ProductId": "9NEXT",
                        "LocalizedProperties": [{"ProductTitle": "External Launcher Game"}],
                        "DisplaySkuAvailabilities": [{"Sku": {"Properties": {"Packages": []}}}],
                    },
                    {
                        "ProductId": "9NUWP",
                        "LocalizedProperties": [{"ProductTitle": "Legacy UWP Game"}],
                        "DisplaySkuAvailabilities": [{"Sku": {"Properties": {"Packages": [
                            {"PackageFormat": "EAppxBundle"}
                        ]}}}],
                    },
                ]
            }

            def fake_http(url: str, timeout: float = 15.0):
                return fake_sigl if "sigls" in url else fake_cat

            with patch("mudosd.providers.xodus._http_json", side_effect=fake_http):
                entries = asyncio.run(prov.catalogue())
            self.assertEqual([e["key"] for e in entries], ["9NGDK"])

            prov._save_auth({"signedIn": True, "gamertag": "Tester", "market": "GB", "productIds": [], "showUnsupported": True})
            with patch("mudosd.providers.xodus._http_json", side_effect=fake_http):
                all_entries = asyncio.run(prov.catalogue())
            self.assertEqual([e["key"] for e in all_entries], ["9NGDK", "9NEXT", "9NUWP"])

    def test_catalogue_does_not_truncate_at_120_and_batches_in_order(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = self._make_ctx(Path(td))
            prov = XodusProvider(ctx)
            prov._save_auth({"signedIn": True, "gamertag": "Tester", "market": "GB", "productIds": []})
            ids = [f"9P{i:04d}" for i in range(150)]
            fake_sigl = [{"id": pid} for pid in ids]
            seen_urls: list[str] = []

            def fake_http(url: str, timeout: float = 15.0):
                seen_urls.append(url)
                if "sigls" in url:
                    self.assertIn("609d944c-d395-4c0a-9ea4-e9f39b52c1ad", url)
                    return fake_sigl
                import urllib.parse
                qs = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
                batch = qs["bigIds"][0].split(",")
                return {
                    "Products": [
                        {
                            "ProductId": pid,
                            "LocalizedProperties": [{"ProductTitle": f"Game {pid}"}],
                            "DisplaySkuAvailabilities": [{"Sku": {"Properties": {"Packages": [
                                {"PackageFormat": "MSIXVC", "ContentId": f"cid-{pid}",
                                 "PlatformDependencies": [{"PlatformName": "Windows.Desktop"}],
                                 "MaxDownloadSizeInBytes": 1000}
                            ]}}}],
                        }
                        for pid in batch
                    ]
                }

            with patch("mudosd.providers.xodus._http_json", side_effect=fake_http):
                entries = asyncio.run(prov.catalogue())
            self.assertEqual([e["key"] for e in entries], ids)
            self.assertEqual(len([u for u in seen_urls if "displaycatalog" in u]), 8)

    def test_catalogue_falls_back_to_legacy_sigl_and_exposes_ea_play(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = self._make_ctx(Path(td))
            prov = XodusProvider(ctx)
            prov._save_auth({"signedIn": True, "gamertag": "Tester", "market": "GB", "productIds": []})
            called_sigls: list[str] = []

            def fake_http(url: str, timeout: float = 15.0):
                if "sigls" in url:
                    called_sigls.append(url)
                    if "609d944c-d395-4c0a-9ea4-e9f39b52c1ad" in url:
                        raise OSError("network down")
                    return [{"id": "9NEA01"}]
                return {
                    "Products": [
                        {
                            "ProductId": "9NEA01",
                            "LocalizedProperties": [{
                                "ProductTitle": "Battlefield 2042",
                                "PublisherName": "Electronic Arts",
                            }],
                            "DisplaySkuAvailabilities": [{"Sku": {"Properties": {"Packages": []}}}],
                        }
                    ]
                }

            with patch("mudosd.providers.xodus._http_json", side_effect=fake_http):
                entries = asyncio.run(prov.catalogue())
            self.assertEqual(len(called_sigls), 2)
            self.assertIn("609d944c-d395-4c0a-9ea4-e9f39b52c1ad", called_sigls[0])
            self.assertIn("fdd9e2a7-0fee-49f6-ad69-4354098401ff", called_sigls[1])
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]["extra"]["partnerLauncher"], "ea")
            self.assertEqual(entries[0]["extra"]["designation"], "EA app")

    def test_installed_ignores_hidden_xodus_chain_views(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = self._make_ctx(Path(td))
            prov = XodusProvider(ctx)
            root = ctx.paths.install_root("xodus")
            real_dir = root / "9MWXF3SRD7QN"
            chain_dir = root / ".xodus-chain-abc123"
            real_dir.mkdir(parents=True)
            chain_dir.mkdir(parents=True)
            marker = '{"productId":"9MWXF3SRD7QN","title":"BALL x PIT","exe":"BALL x PIT.exe","size":100}'
            (real_dir / ".mudos-xodus.json").write_text(marker)
            (chain_dir / ".mudos-xodus.json").write_text(marker)
            found = prov._installed()
            self.assertEqual(found["9MWXF3SRD7QN"]["path"], str(real_dir))

    def test_launch_rejects_empty_install_path_instead_of_cwd(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = self._make_ctx(Path(td))
            prov = XodusProvider(ctx)
            prov.exe = "/usr/bin/xodus-cli"
            game = {"id": "xodus:9NEMPTY", "key": "9NEMPTY", "title": "Not Installed", "install_path": "", "extra": {}}
            from mudosd.providers.base import ProviderError
            with self.assertRaises(ProviderError):
                asyncio.run(prov.launch(game))


if __name__ == "__main__":
    unittest.main()


FAKE_CLI = r'''#!/usr/bin/env python3
# A stand-in xodus-cli speaking Nexus sign-in protocol 1 (two legs, like Microsoft's).
import json, sys
args = sys.argv[1:]
if args[:1] == ["profile"]:
    print(json.dumps({"schema": 1, "gamertag": "FakeTag"})); sys.exit(0)
if "--keyring-broken" in open(__file__ + ".mode").read():
    print("NEXUS_CREDENTIAL_ERROR_V1 keyring-unavailable", file=sys.stderr); sys.exit(1)
assert args == ["--external-webview-stdio", "login"], args
def emit(v): print("NEXUS_AUTH_V1 " + json.dumps(v), flush=True)
print("Provisioning device", flush=True)   # other output is not a frame
emit({"type": "ready", "version": 1})
assert json.loads(sys.stdin.readline()) == {"type": "hello", "version": 1}
emit({"type": "open", "session": 1, "title": "t", "url": "https://login.live.com/ppsecure/InlineLogin.srf?x=1",
      "headers": {"hostapp": "CloudExperienceHost"}})
ev = json.loads(sys.stdin.readline())
assert ev["type"] == "ipc" and ev["session"] == 1
ctx = json.loads(ev["payload"])["value"]["context"]
emit({"type": "context", "session": 1, "context": ctx})
ev = json.loads(sys.stdin.readline())
assert json.loads(ev["payload"])["sDAToken"] == "a"
emit({"type": "close", "session": 1})
emit({"type": "open", "session": 2, "title": "t", "url": "https://login.live.com/finish", "headers": {}})
ev = json.loads(sys.stdin.readline())
assert ev["session"] == 2
emit({"type": "close", "session": 2})
sys.exit(0)
'''


class XodusHostedSignInTests(unittest.TestCase):
    def _setup(self, tmp: Path, mode: str = ""):
        paths = Paths(home=tmp / "home", runtime=tmp / "run")
        paths.ensure()
        ctx = Context(paths=paths, db=Database(paths.database), rpc=RpcServer(paths.socket))
        sent: list[tuple[str, dict]] = []
        ctx.rpc.notify = lambda method, params=None: sent.append((method, params))
        cli = tmp / "xodus-cli"
        cli.write_text(FAKE_CLI)
        cli.chmod(0o755)
        Path(str(cli) + ".mode").write_text(mode)
        prov = XodusProvider(ctx)
        prov.exe = str(cli)
        return prov, sent

    @staticmethod
    async def _until(sent, pred, timeout=10.0):
        for _ in range(int(timeout / 0.02)):
            hit = [p for m, p in sent if pred(m, p)]
            if hit:
                return hit[-1]
            await asyncio.sleep(0.02)
        raise AssertionError(f"no matching notification in {sent}")

    def test_two_leg_sign_in_relays_page_and_saves_account(self):
        async def go(tmp):
            prov, sent = self._setup(tmp)
            req = (await prov.sign_in_start()).as_dict()
            self.assertEqual(req["method"], "webview")
            self.assertEqual(req["session"], "1")
            self.assertTrue(req["url"].startswith("https://login.live.com/"))
            self.assertEqual(req["headers"], {"hostapp": "CloudExperienceHost"})
            self.assertIn("MSAppHost", req["host"]["userAgent"])
            invoke = {"type": "invoke", "value": {"name": "CloudExperienceHost.getContext", "context": 'q"1'}}
            await prov.sign_in_message({"type": "ipc", "session": 1, "payload": json.dumps(invoke)})
            ctx = await self._until(sent, lambda m, p: m == "signin.host" and p["op"] == "context")
            self.assertEqual(ctx["context"], 'q"1')
            await prov.sign_in_message({"type": "ipc", "session": 1, "payload": json.dumps({"sDAToken": "a"})})
            nxt = await self._until(sent, lambda m, p: m == "signin.update")
            self.assertEqual((nxt["session"], nxt["url"]), (2, "https://login.live.com/finish"))
            await prov.sign_in_message({"type": "ipc", "session": 2, "payload": "{}"})
            await self._until(sent, lambda m, p: m == "signin.host" and p["op"] == "done")
            await prov.sign_in_complete("hosted", "2")
            self.assertEqual((await prov.account())["name"], "FakeTag")
            self.assertTrue(prov.has_credentials())

        with tempfile.TemporaryDirectory() as td:
            asyncio.run(go(Path(td)))

    def test_missing_keyring_is_explained(self):
        async def go(tmp):
            prov, _ = self._setup(tmp, "--keyring-broken")
            with self.assertRaises(ProviderError) as cm:
                await prov.sign_in_start()
            self.assertIn("keyring", str(cm.exception))
            self.assertIsNone(prov._login)

        with tempfile.TemporaryDirectory() as td:
            asyncio.run(go(Path(td)))

    def test_cancel_ends_the_sign_in_and_rejects_late_messages(self):
        async def go(tmp):
            prov, _ = self._setup(tmp)
            await prov.sign_in_start()
            proc = prov._login.proc
            await prov.sign_in_cancel()
            self.assertIsNotNone(proc.returncode)
            with self.assertRaises(ProviderError):
                await prov.sign_in_message({"type": "ipc", "session": 1, "payload": "{}"})
            with self.assertRaises(ProviderError):
                await prov.sign_in_complete("hosted")
            self.assertFalse(prov.has_credentials())

        with tempfile.TemporaryDirectory() as td:
            asyncio.run(go(Path(td)))

    def test_rejects_malformed_page_messages(self):
        async def go(tmp):
            prov, _ = self._setup(tmp)
            await prov.sign_in_start()
            try:
                for bad in ({"type": "open", "session": 1}, {"type": "ipc", "session": "1", "payload": ""},
                            {"type": "ipc", "session": 1, "payload": 5}, {"type": "ipc", "session": True}):
                    with self.assertRaises(ProviderError):
                        await prov.sign_in_message(bad)
            finally:
                await prov.sign_in_cancel()

        with tempfile.TemporaryDirectory() as td:
            asyncio.run(go(Path(td)))


class ProviderListTests(unittest.TestCase):
    def test_one_failing_store_does_not_empty_the_list(self):
        from mudosd.library import Library
        async def go(tmp):
            paths = Paths(home=tmp / "home", runtime=tmp / "run"); paths.ensure()
            ctx = Context(paths=paths, db=Database(paths.database), rpc=RpcServer(paths.socket))
            ok = XodusProvider(ctx)
            class Broken(XodusProvider):
                id = "broken"
                async def available(self):
                    raise RuntimeError("first boot")
            lib = Library.__new__(Library)
            lib.ctx = ctx; lib.providers = {"broken": Broken(ctx), "xodus": ok}
            lib._settled = set(); lib._refreshing = {}; lib._provider_state = {}
            lib.signed_in = lambda p: _none()
            states = await lib.rpc_providers()
            self.assertEqual([s["id"] for s in states], ["broken", "xodus"])
            self.assertFalse(states[0]["available"])
            self.assertIn("first boot", states[0]["error"])
        async def _none():
            return (None,)
        with tempfile.TemporaryDirectory() as td:
            asyncio.run(go(Path(td)))

    def test_slow_store_listed_as_checking_then_pushed(self):
        from mudosd.library import Library
        async def go(tmp):
            paths = Paths(home=tmp / "home", runtime=tmp / "run"); paths.ensure()
            ctx = Context(paths=paths, db=Database(paths.database), rpc=RpcServer(paths.socket))
            sent = []
            ctx.rpc.notify = lambda method, params: sent.append((method, params))
            class Slow(XodusProvider):
                id = "slow"
                async def available(self):
                    await asyncio.sleep(0.3)
                    return True, ""
            lib = Library.__new__(Library)
            lib.ctx = ctx; lib.providers = {"slow": Slow(ctx), "xodus": XodusProvider(ctx)}
            lib._settled = set(); lib._refreshing = {}; lib._provider_state = {}
            async def signed_in(p):
                return (None,)
            lib.signed_in = signed_in
            lib.STATE_WAIT = 0.05
            t0 = asyncio.get_running_loop().time()
            states = await lib.rpc_providers()
            self.assertLess(asyncio.get_running_loop().time() - t0, 0.25)
            self.assertEqual([s["id"] for s in states], ["slow", "xodus"])
            self.assertEqual(states[0]["reason"], "Checking…")
            self.assertTrue(states[0]["needsAccount"])
            await asyncio.sleep(0.4)
            self.assertEqual([(m, p["id"], p["available"]) for m, p in sent], [("provider.changed", "slow", True)])
        with tempfile.TemporaryDirectory() as td:
            asyncio.run(go(Path(td)))
