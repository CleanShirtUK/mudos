"""Tests for Xodus Xbox PC / Game Pass provider (F1)."""

from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from mudosd.context import Context
from mudosd.db import Database
from mudosd.paths import Paths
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
            prov.account = AsyncMock(return_value={"name": "FakeTag"})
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
            self.assertEqual(spec.pointer_windows, (r"^Nexus - Cloud saves$",))
            from mudosd.launcher import _failure_reason

            self.assertIn("own", _failure_reason(spec.failure_reasons, ["Microsoft did not grant a license"]))
            # explain_failure is attached unconditionally even when gamepass is False.
            self.assertIsNotNone(spec.explain_failure)
            ctx.launcher = AsyncMock()
            ctx.launcher._proc.returncode = 1
            self.assertIn("refused to launch", asyncio.run(spec.explain_failure([])))
            prov.account = AsyncMock(return_value=None)
            self.assertIn("not signed in", asyncio.run(spec.explain_failure([])))
            prov.account = AsyncMock(return_value={"name": "FakeTag"})

            game["extra"]["entitlement"] = "gamepass"
            prov.membership = AsyncMock(return_value={"tier": None, "owned": []})
            with patch("mudosd.providers.windows.umu_id", return_value="umu-default"):
                spec = asyncio.run(prov.launch(game))
            for line in ("No entitlement", "subscription expired", "license denied", "exit code 1", "invalid token"):
                self.assertIn("Game Pass", _failure_reason(spec.failure_reasons, [line]))
            ctx.launcher._proc.returncode = 1
            self.assertIn("Game Pass", asyncio.run(spec.explain_failure([])))
            ctx.launcher._proc.returncode = 0
            self.assertEqual(asyncio.run(spec.explain_failure([])), "")

    def test_signed_out_launch_fails_before_service_start(self):
        with tempfile.TemporaryDirectory() as td:
            prov = XodusProvider(self._make_ctx(Path(td)))
            prov.exe = "xodus-cli"
            prov._ensure_service = AsyncMock(side_effect=AssertionError("should not start service"))
            prov.account = AsyncMock(return_value=None)
            game = {"key": "9NTEST", "title": "Balatro", "install_path": td, "extra": {"market": "GB"}}
            with self.assertRaisesRegex(ProviderError, "not signed in"):
                asyncio.run(prov.launch(game))
            prov._ensure_service.assert_not_awaited()

    def test_expired_pass_blocks_only_subscription_launch_before_starting_service(self):
        with tempfile.TemporaryDirectory() as td:
            prov = XodusProvider(self._make_ctx(Path(td)))
            prov.exe = "xodus-cli"
            prov._ensure_service = AsyncMock(side_effect=ProviderError("reached runtime"))
            prov.account = AsyncMock(return_value={"name": "FakeTag"})
            game = {"key": "9NTEST", "title": "Balatro", "install_path": td,
                    "extra": {"entitlement": "gamepass", "market": "GB"}}
            prov.membership = AsyncMock(return_value={"tier": "none", "owned": []})
            with self.assertRaisesRegex(ProviderError, "renew Game Pass"):
                asyncio.run(prov.launch(game))
            prov._ensure_service.assert_not_awaited()
            prov.membership.return_value["owned"] = ["9NTEST"]
            with self.assertRaisesRegex(ProviderError, "reached runtime"):
                asyncio.run(prov.launch(game))

    def test_catalogue_hides_unsupported_by_default(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = self._make_ctx(Path(td))
            prov = XodusProvider(ctx)
            prov.exe = ""   # no membership check: the unknown-tier fallback (OBS-10)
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
            prov.exe = ""   # no membership check: the unknown-tier fallback (OBS-10)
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
            prov.exe = ""   # no membership check: the unknown-tier fallback (OBS-10)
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

    def test_offline_catalogue_raises_instead_of_emptying_the_list(self):
        """P1-13: a boot before Wi-Fi is up must not delete every Game Pass row."""
        from mudosd.providers.base import ProviderError
        with tempfile.TemporaryDirectory() as td:
            ctx = self._make_ctx(Path(td))
            prov = XodusProvider(ctx)
            prov.exe = ""
            prov._save_auth({"signedIn": True, "gamertag": "Tester", "market": "GB", "productIds": ["9PCUSTOM"]})

            def offline(url: str, timeout: float = 15.0):
                raise OSError("network is unreachable")

            with patch("mudosd.providers.xodus._http_json", side_effect=offline), \
                    self.assertRaises(ProviderError):
                asyncio.run(prov.catalogue())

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
            lib.held = False; lib._settled = set(); lib._refreshing = {}; lib._provider_state = {}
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
            lib.held = False; lib._settled = set(); lib._refreshing = {}; lib._provider_state = {}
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


# OBS-10: a PC Game Pass list with one plain, one EA Play and one Ubisoft+ title.
MEMBERSHIP_SIGL = [{"id": "9NGPGAME0001"}, {"id": "9NEAPLAY0001"}, {"id": "9NUBIPLUS001"}]


class MembershipTests(unittest.TestCase):
    """OBS-10: the Xodus catalogue follows the account's Game Pass membership."""

    NOW = 1_800_000_000.0   # 2027-01-15

    def _make_prov(self, tmp: Path) -> XodusProvider:
        paths = Paths(home=tmp / "home", runtime=tmp / "run")
        paths.ensure()
        ctx = Context(paths=paths, db=Database(paths.database), rpc=RpcServer(paths.socket))
        prov = XodusProvider(ctx)
        prov.exe = "/fake/xodus-cli"
        prov._save_auth({"signedIn": True, "gamertag": "Tester", "market": "GB", "productIds": []})
        return prov

    # ---- parsing -----------------------------------------------------------
    def test_parse_subscription_block_and_entitlements(self):
        from mudosd.providers.xodus import parse_membership
        block = json.dumps({"schema": "nexus-subscription-v2", "account": "a",
                            "subscription": {"status": "active", "productIds": ["CFQ7TTC0KGQ8"]},
                            "checkedAt": "2027-01-15T00:00:00Z", "validUntil": "2027-01-15T06:00:00Z"})
        self.assertEqual(parse_membership(block, self.NOW), {"tier": "pc", "owned": []})
        ents = json.dumps({"market": "GB", "entitlements": [
            {"productId": "CFQ7TTC0KGQ8", "status": "Active"},
            {"productId": "CFQ7TTC0KHS0", "status": "Active", "endDate": "2027-06-01T00:00:00Z"},
            {"productId": "9NBLGGH4R315", "status": "Active"},              # an owned game
            {"productId": "9PLAPSED0000", "endDate": "2020-01-01T00:00:00Z"},  # ended
            {"productId": "9NREVOKED000", "status": "Revoked"},
        ]})
        # Log lines before the JSON are skipped; the best membership wins.
        self.assertEqual(parse_membership("starting\n" + ents, self.NOW),
                         {"tier": "ultimate", "owned": ["9NBLGGH4R315"]})

    def test_parse_real_report_reads_membership_from_satisfied_by(self):
        """The shape a console's xodus-cli printed (2026-12-20): no
        subscription productId, every Game Pass title satisfied by the
        narrowest pass granting it; only unsatisfied ones are owned."""
        from mudosd.providers.xodus import parse_membership

        def ent(pid, by, end="2027-03-01T00:00:00Z"):
            return {"productId": pid, "status": "Active", "endDate": end, "isTrial": False,
                    "satisfiedByProductId": by, "sharingSource": "None", "special": False, "isPositron": False}
        report = {"schema": 1, "account": "a", "market": "GB", "checkedAt": "2027-01-15T00:00:00Z",
                  "skippedEntitlements": 0, "entitlements": [
                      ent("9NESSENTIAL1", "CFQ7TTC0K5DJ"), ent("9NPCPASS0001", "CFQ7TTC0KGQ8"),
                      ent("9NCONSOLE001", "CFQ7TTC0K6L8"), ent("9NEAPLAY0001", "CFQ7TTBZT8LN"),
                      ent("9NULTIMATE01", "CFQ7TTC0KHS0"),
                      ent("9NBOUGHT0001", "", "9999-12-31T23:59:59Z"),
                      ent("9NBUNDLED001", "9NQLBUNDLE01", "9999-12-31T23:59:59Z")]}
        self.assertEqual(parse_membership(json.dumps(report), self.NOW),
                         {"tier": "ultimate", "owned": ["9NBOUGHT0001", "9NBUNDLED001"]})
        # PC Game Pass alone: its titles and Essential's (it includes them).
        pc = dict(report, entitlements=[e for e in report["entitlements"]
                                        if e["satisfiedByProductId"] not in ("CFQ7TTC0KHS0", "CFQ7TTC0K6L8")])
        self.assertEqual(parse_membership(json.dumps(pc), self.NOW)["tier"], "pc")
        # Lapsed: the granted titles' end dates have passed.
        lapsed = dict(report, entitlements=[ent("9NPCPASS0001", "CFQ7TTC0KGQ8", "2026-01-01T00:00:00Z"),
                                            ent("9NBOUGHT0001", "", "9999-12-31T23:59:59Z")])
        self.assertEqual(parse_membership(json.dumps(lapsed), self.NOW),
                         {"tier": "none", "owned": ["9NBOUGHT0001"]})

    def test_parse_no_membership_unknown_and_garbage(self):
        from mudosd.providers.xodus import parse_membership
        expired = json.dumps({"entitlements": [
            {"productId": "CFQ7TTC0KHS0", "endDate": "2026-01-01T00:00:00Z"}]})
        self.assertEqual(parse_membership(expired, self.NOW)["tier"], "none")
        self.assertEqual(parse_membership(json.dumps({"entitlements": []}), self.NOW)["tier"], "none")
        inactive = json.dumps({"subscription": {"status": "inactive", "productIds": []}})
        self.assertEqual(parse_membership(inactive, self.NOW)["tier"], "none")
        self.assertEqual(parse_membership(json.dumps({"entitlements": [
            {"productId": "CFQ7TTC0K5DJ"}]}), self.NOW)["tier"], "essential")
        # A partial read with no membership in it proves nothing.
        self.assertIsNone(parse_membership(json.dumps({"entitlements": [], "partial": True}), self.NOW))
        self.assertIsNone(parse_membership("error: not signed in", self.NOW))
        self.assertIsNone(parse_membership("", self.NOW))

    # ---- catalogue ---------------------------------------------------------

    def _fake_http(self, sigl_calls):
        def pkg(pid):
            return [{"PackageFormat": "MSIXVC", "ContentId": f"cid-{pid}",
                     "PlatformDependencies": [{"PlatformName": "Windows.Desktop"}]}]
        products = {
            "9NGPGAME0001": {"LocalizedProperties": [{"ProductTitle": "Game Pass Game"}], "pk": pkg("9NGPGAME0001")},
            "9NEAPLAY0001": {"LocalizedProperties": [{"ProductTitle": "EA Play Game", "PublisherName": "Electronic Arts"}], "pk": []},
            "9NUBIPLUS001": {"LocalizedProperties": [{"ProductTitle": "Ubisoft+ Game", "PublisherName": "Ubisoft"}], "pk": []},
            "9NOWNED00001": {"LocalizedProperties": [{"ProductTitle": "Bought Game"}], "pk": pkg("9NOWNED00001"),
                             "ProductType": "Game"},
            "9NOWNEDDLC01": {"LocalizedProperties": [{"ProductTitle": "Bought Add-on"}], "pk": pkg("9NOWNEDDLC01"),
                             "ProductType": "Durable"},
        }

        def fake_http(url: str, timeout: float = 15.0):
            if "sigls" in url:
                sigl_calls.append(url)
                return MEMBERSHIP_SIGL
            import urllib.parse
            ids = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["bigIds"][0].split(",")
            out = []
            for pid in ids:
                if pid not in products:      # the Store lists unknown ids as nothing
                    continue
                p = dict(products[pid])
                p["ProductId"] = pid
                p["DisplaySkuAvailabilities"] = [{"Sku": {"Properties": {"Packages": p.pop("pk")}}}]
                out.append(p)
            return {"Products": out}
        return fake_http

    def _catalogue(self, prov, library_out):
        from mudosd import procutil
        calls = []
        run = AsyncMock(side_effect=library_out) if isinstance(library_out, Exception) else AsyncMock(return_value=library_out)
        with patch("mudosd.providers.xodus._http_json", side_effect=self._fake_http(calls)), \
             patch.object(procutil, "run", run):
            entries = asyncio.run(prov.catalogue())
        return sorted(e["key"] for e in entries), calls, run

    def _library(self, *pids):
        return json.dumps({"entitlements": [{"productId": p, "status": "Active"} for p in pids]})

    def test_ultimate_gets_everything_pc_game_pass_no_ubisoft_plus(self):
        with tempfile.TemporaryDirectory() as td:
            prov = self._make_prov(Path(td))
            keys, sigls, run = self._catalogue(prov, self._library("CFQ7TTC0KHS0"))
            self.assertEqual(keys, ["9NEAPLAY0001", "9NGPGAME0001", "9NUBIPLUS001"])
            self.assertEqual(run.await_args.args[0], ["/fake/xodus-cli", "library", "--json", "--market", "GB"])
            self.assertIn("609d944c-d395-4c0a-9ea4-e9f39b52c1ad", sigls[0])
        with tempfile.TemporaryDirectory() as td:
            prov = self._make_prov(Path(td))
            keys, _, _ = self._catalogue(prov, self._library("CFQ7TTC0KGQ8"))
            self.assertEqual(keys, ["9NEAPLAY0001", "9NGPGAME0001"])

    def test_no_pc_game_pass_lists_owned_games_only(self):
        for membership in ((), ("CFQ7TTC0K6L8",)):
            with tempfile.TemporaryDirectory() as td:
                prov = self._make_prov(Path(td))
                keys, sigls, _ = self._catalogue(prov, self._library(*membership, "9NOWNED00001", "9NOWNEDDLC01"))
                self.assertEqual(sigls, [], membership)                   # no Game Pass list is even read
                self.assertEqual(keys, ["9NOWNED00001"], membership)      # owned game, not its add-on
                self.assertEqual(prov._auth()["membership"]["tier"],
                                 {(): "none", ("CFQ7TTC0K6L8",): "console"}[membership])

    def test_essential_and_premium_read_their_own_pc_lists(self):
        for bigid, tier, sigl in (("CFQ7TTC0P85B", "premium", "09a72c0d-c466-426a-9580-b78955d8173a"),
                                  ("CFQ7TTC0K5DJ", "essential", "34031711-5a70-4196-bab7-45757dc2294e")):
            with tempfile.TemporaryDirectory() as td:
                prov = self._make_prov(Path(td))
                keys, sigls, _ = self._catalogue(prov, self._library(bigid, "9NOWNED00001"))
                self.assertEqual(prov._auth()["membership"]["tier"], tier)
                self.assertEqual(len(sigls), 1, tier)
                self.assertIn(sigl, sigls[0])
                self.assertIn("platformContext=pc", sigls[0])
                self.assertIn("subscriptionContext=" + bigid.lower(), sigls[0])
                # Their list, owned games; no EA Play or Ubisoft+ titles.
                self.assertEqual(keys, ["9NGPGAME0001", "9NOWNED00001"], tier)

    def test_installed_games_stay_whatever_the_membership(self):
        with tempfile.TemporaryDirectory() as td:
            prov = self._make_prov(Path(td))
            game = prov.ctx.paths.install_root(prov.id) / "9NOLDGAME001"
            game.mkdir(parents=True)
            (game / ".mudos-xodus.json").write_text(json.dumps({"productId": "9NOLDGAME001", "title": "Old Game"}))
            keys, _, _ = self._catalogue(prov, self._library())
            self.assertEqual(keys, ["9NOLDGAME001"])

    def test_check_is_cached_and_failures_fall_back_safely(self):
        from mudosd import procutil
        from mudosd.providers import xodus as xmod
        with tempfile.TemporaryDirectory() as td:
            prov = self._make_prov(Path(td))
            self._catalogue(prov, self._library("CFQ7TTC0KGQ8"))
            # Within the TTL the CLI is not asked again.
            keys, _, run = self._catalogue(prov, self._library())
            run.assert_not_awaited()
            self.assertEqual(keys, ["9NEAPLAY0001", "9NGPGAME0001"])
            # Past the TTL a failed check (offline) keeps the last answer...
            auth = prov._auth()
            auth["membership"]["checkedAt"] -= xmod.MEMBERSHIP_TTL + 60
            prov._save_auth(auth)
            keys, _, run = self._catalogue(prov, procutil.CommandError(["xodus-cli"], 1, "offline"))
            run.assert_awaited()
            self.assertEqual(keys, ["9NEAPLAY0001", "9NGPGAME0001"])
            # ...as does an answer that could not verify the membership.
            keys, _, _ = self._catalogue(prov, json.dumps({"entitlements": [{"productId": "9NOWNED00001"}],
                                                           "partial": True}))
            self.assertEqual(keys, ["9NEAPLAY0001", "9NGPGAME0001", "9NOWNED00001"])
            # Past a week with no answer: unknown, so the full list as before.
            auth = prov._auth()
            auth["membership"]["checkedAt"] -= xmod.MEMBERSHIP_STALE + 60
            prov._save_auth(auth)
            keys, _, _ = self._catalogue(prov, procutil.CommandError(["xodus-cli"], 1, "offline"))
            self.assertEqual(keys, ["9NEAPLAY0001", "9NGPGAME0001", "9NUBIPLUS001"])

    def test_dedupe_entries_collapses_gdk_bundle_and_keeps_direct_sku(self):
        from mudosd.providers.xodus import _dedupe_entries

        entries = [
            {
                "key": "9P2CHXX6D861",
                "title": "Assassin's Creed Origins",
                "installed": False,
                "art": {"cover": "https://img/bundle-cover.jpg"},
                "extra": {"designation": "GDK Bundle", "bundledIds": ["9NC2HVPRQQ9F"], "owned": True},
            },
            {
                "key": "9NC2HVPRQQ9F",
                "title": "Assassin's Creed Origins",
                "installed": False,
                "art": {},
                "extra": {"designation": "GDK / MSIXVC", "contentId": "cid-1"},
            },
            {
                "key": "9NP1P1WFS0LB",
                "title": "Halo Infinite",
                "installed": False,
                "art": {"hero": "https://img/halo-hero.jpg"},
                "extra": {"designation": "GDK Bundle", "bundledIds": ["9PD22XJDR74N", "9PP5G1F0C2B6"]},
            },
            {
                "key": "9PP5G1F0C2B6",
                "title": "Halo Infinite",
                "installed": False,
                "art": {"cover": "https://img/halo-cover.jpg"},
                "extra": {"designation": "GDK / MSIXVC", "contentId": "cid-2"},
            },
        ]
        deduped = _dedupe_entries(entries)
        self.assertEqual([e["key"] for e in deduped], ["9NC2HVPRQQ9F", "9PP5G1F0C2B6"])
        self.assertEqual(deduped[0]["art"]["cover"], "https://img/bundle-cover.jpg")
        self.assertTrue(deduped[0]["extra"]["owned"])
        self.assertEqual(deduped[1]["art"]["cover"], "https://img/halo-cover.jpg")
        self.assertEqual(deduped[1]["art"]["hero"], "https://img/halo-hero.jpg")

    def test_parse_nexus_progress_formats(self):
        from mudosd.providers.xodus import _parse_nexus_progress

        fields = _parse_nexus_progress(
            'NEXUS_PROGRESS {"stage":"downloading","networkBytes":400,"reusedBytes":100,"totalBytes":1000,"bytesPerSec":250}'
        )
        self.assertEqual(fields, {
            "stage": "Downloading & decrypting",
            "downloaded": 500,
            "total": 1000,
            "rate": 250.0,
            "progress": 0.5,
        })
        pct = _parse_nexus_progress('{"phase":"finalizing","percent":99}')
        self.assertEqual(pct, {"stage": "Finalizing", "progress": 0.99})
        self.assertIsNone(_parse_nexus_progress("plain log line"))
        self.assertIsNone(_parse_nexus_progress("{}"))

    def test_install_passes_progress_json_flag(self):
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from unittest import mock

        from mudosd.providers.xodus import XodusProvider

        seen_argv = []
        p = XodusProvider.__new__(XodusProvider)
        p.exe = "/usr/lib/mudos/bin/xodus-cli"
        p.ctx = mock.Mock()
        p.ctx.paths.install_root.return_value = Path(tempfile.mkdtemp())
        p.ctx.runners.discover.return_value = [{"source": "proton-xo"}]
        p.ctx.db.conn.execute = mock.Mock()
        p.ctx.db.conn.commit = mock.Mock()
        p._auth = lambda: {"market": "GB"}
        job = SimpleNamespace(update=mock.Mock())
        game = {"id": "xodus:9AAA", "key": "9AAA", "title": "Test", "extra": {"productId": "9AAA", "contentId": "cid-1"}}

        async def fake_stream(argv, on_line):
            seen_argv.append(argv)
            on_line('NEXUS_PROGRESS {"stage":"downloading","networkBytes":50,"reusedBytes":0,"totalBytes":100,"bytesPerSec":25}')
            (Path(argv[3]) / ".xodus-streaming.msixvc").write_text("ok")

        with mock.patch("mudosd.providers.xodus.procutil.stream", side_effect=fake_stream):
            asyncio.run(p.install(game, job))
        self.assertIn("--progress-json", seen_argv[0])
        self.assertTrue(any(c.kwargs.get("downloaded") == 50 and c.kwargs.get("progress") == 0.5 for c in job.update.call_args_list))
