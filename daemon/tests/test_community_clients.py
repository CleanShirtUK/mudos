"""Community clients (recipes/community-clients): recipes, verified installs
into their own folder or over the game's, removal that puts the game back, the
game's start rewritten (by mudosd and by mudos-game-wrapper alike), and the
library keeping a game a client rescues from EA Javelin playable."""

from __future__ import annotations

import hashlib
import io
import json
import runpy
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from mudosd import community_clients as cc
from mudosd.community_clients import (
    CommunityClients,
    load_recipes,
    parse_recipe,
    pick_release,
    rewrite_command,
)
from mudosd.context import Context
from mudosd.db import Database
from mudosd.library import COMMUNITY, Library, use_community_clients
from mudosd.paths import Paths
from mudosd.providers.base import LaunchSpec
from mudosd.rpc import RpcError, RpcServer

REPO = Path(__file__).resolve().parents[2]
WRAPPER = REPO / "system/lib/mudos-game-wrapper"


def recipe_data(**over) -> dict:
    data = {"id": "demo", "name": "Demo", "source": {"repo": "a/b", "assets": [r"^Demo\.exe$"]},
            "install": {"layout": "separate"},
            "launch": {"replace_exe": "Game.exe", "exe": "Demo.exe"},
            "games": [{"provider": "steam", "app_id": "42"}]}
    for key, value in over.items():
        data[key] = value
    return data


class FakeJob:
    def __init__(self) -> None:
        self.updates: list[dict] = []

    def update(self, **fields) -> None:
        self.updates.append(fields)

    def run_token(self) -> int:
        return 0

    def check_stop(self, token=None) -> None:
        pass


def asset(name: str, data: bytes, digest: str | None = None) -> dict:
    return {"name": name, "browser_download_url": f"https://example.invalid/{name}", "size": len(data),
            "digest": digest if digest is not None else "sha256:" + hashlib.sha256(data).hexdigest()}


def zipped(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


class Recipes(unittest.TestCase):
    def test_shipped_recipes_load(self) -> None:
        recipes = load_recipes([REPO / "recipes"])
        self.assertEqual(set(recipes), {"reskate", "northstar"})
        reskate, northstar = recipes["reskate"], recipes["northstar"]
        self.assertEqual(reskate.layout, "separate")
        self.assertTrue(reskate.replaces_vanilla)
        self.assertEqual(reskate.replace_exe, "EAAntiCheat.GameServiceLauncher.exe")
        self.assertEqual(reskate.exe, "ReSkateLauncher.exe")
        self.assertTrue(reskate.matches({"id": "steam:3354750", "provider": "steam", "title": "skate.",
                                         "extra": {"appId": "3354750"}}))
        self.assertEqual(northstar.layout, "overlay")
        self.assertFalse(northstar.replaces_vanilla)
        self.assertEqual(northstar.args, ["-northstar"])
        self.assertEqual(northstar.env, {"WINEDLLOVERRIDES": "wsock32=n,b"})
        self.assertTrue(northstar.matches({"id": "steam:1237970", "provider": "steam", "title": "Titanfall 2",
                                           "extra": {"appId": "1237970"}}))
        self.assertTrue(northstar.matches({"id": "ea:tf2", "provider": "ea", "title": "Titanfall™ 2", "extra": {}}))
        self.assertFalse(northstar.matches({"id": "steam:1", "provider": "steam", "title": "Titanfall 2",
                                            "extra": {"appId": "1"}}))  # an app id is exact

    def test_bad_recipes_are_refused(self) -> None:
        bad = [
            {"id": "Bad Id"},
            {"source": {"repo": "not-a-repo", "assets": ["x"]}},
            {"source": {"repo": "a/b", "assets": []}},
            {"source": {"repo": "a/b", "assets": ["("]}},
            {"install": {"layout": "anywhere"}},
            {"kind": "trainer"},
            {"launch": {"replace_exe": "Game.exe"}},                       # no exe to swap in
            {"launch": {}},                                                # changes nothing
            {"launch": {"append_after": "Game.exe", "args": ["-x"]}},      # separate with no exe
            {"launch": {"replace_exe": "../Game.exe", "exe": "Demo.exe"}},
            {"games": []},
            {"games": [{"provider": "steam"}]},
        ]
        for over in bad:
            with self.subTest(over=over), self.assertRaises((ValueError, Exception)):
                parse_recipe(recipe_data(**over))

    def test_a_bad_file_is_skipped_not_fatal(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td) / "community-clients"
            folder.mkdir()
            (folder / "broken.toml").write_text("id = [")
            (folder / "ok.toml").write_text('id = "ok"\n[source]\nrepo = "a/b"\nassets = ["^x$"]\n'
                                            '[install]\nlayout = "overlay"\n[launch]\nappend_after = "G.exe"\n'
                                            'args = ["-y"]\n[[games]]\nprovider = "ea"\ntitle = "G"\n')
            with self.assertLogs("mudosd.clients", "ERROR"):
                self.assertEqual(list(load_recipes([Path(td)])), ["ok"])


class Releases(unittest.TestCase):
    def setUp(self) -> None:
        self.recipe = parse_recipe(recipe_data(source={"repo": "a/b", "assets": [r"^Demo\.exe$", r"^Demo\.dll$"]}))

    def test_newest_stable_release_with_every_asset(self) -> None:
        releases = [
            {"tag_name": "20261220-Hotfix", "prerelease": True,
             "assets": [asset("Demo.exe", b"1"), asset("Demo.dll", b"1")]},
            {"tag_name": "20261219", "assets": [asset("Demo.exe", b"2")]},               # missing the dll
            {"tag_name": "20261215", "assets": [asset("Demo.exe", b"3"), asset("Demo.dll", b"4"),
                                                asset("launcher.json", b"{}")]},
        ]
        tag, picked = pick_release(releases, self.recipe)
        self.assertEqual(tag, "20261215")
        self.assertEqual([a["name"] for a in picked], ["Demo.exe", "Demo.dll"])
        self.assertEqual(picked[0]["sha256"], hashlib.sha256(b"3").hexdigest())

    def test_no_published_checksum_no_install(self) -> None:
        releases = [{"tag_name": "1", "assets": [asset("Demo.exe", b"x", digest=""), asset("Demo.dll", b"y")]}]
        with self.assertRaisesRegex(ValueError, "checksum"):
            pick_release(releases, self.recipe)

    def test_nothing_matching(self) -> None:
        with self.assertRaisesRegex(ValueError, "No release"):
            pick_release([{"tag_name": "1", "draft": True, "assets": []}], self.recipe)


class CommandRewrite(unittest.TestCase):
    REWRITES = [
        ({"replace": {"EAAntiCheat.GameServiceLauncher.exe": "/c/ReSkateLauncher.exe"}},
         ["proton", "waitforexitandrun", "/games/skate/EAAntiCheat.GameServiceLauncher.exe", "-x"],
         ["proton", "waitforexitandrun", "/c/ReSkateLauncher.exe", "-x"]),
        ({"append": {"Titanfall2.exe": ["-northstar"]}},
         ["proton", "run", "Z:\\games\\Titanfall2\\titanfall2.exe", "-novid"],
         ["proton", "run", "Z:\\games\\Titanfall2\\titanfall2.exe", "-northstar", "-novid"]),
        ({"append": {"Titanfall2.exe": ["-northstar"]}},
         ["Titanfall2.exe", "-northstar"], ["Titanfall2.exe", "-northstar"]),     # not twice
        ({}, ["aurelia", "play", "1"], ["aurelia", "play", "1"]),
    ]

    def test_daemon_and_wrapper_agree(self) -> None:
        wrapper = runpy.run_path(str(WRAPPER), run_name="wrapper")
        for rewrite, argv, want in self.REWRITES:
            with self.subTest(argv=argv):
                self.assertEqual(rewrite_command(argv, rewrite), want)
                self.assertEqual(wrapper["rewrite_command"](argv, rewrite), want)


class Manager(unittest.TestCase):
    def setUp(self) -> None:
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        root = Path(self.td.name)
        paths = Paths(home=root / "home", runtime=root / "run")
        paths.ensure()
        self.ctx = Context(paths=paths, db=Database(paths.database), rpc=RpcServer(paths.socket))
        self.recipes = load_recipes([REPO / "recipes"])
        self.clients = CommunityClients(self.ctx, self.recipes)
        self.serve: dict[str, bytes] = {}

    def releases(self, tag: str, files: dict[str, bytes], digests: dict[str, str] | None = None) -> None:
        self.serve = {f"https://example.invalid/{n}": d for n, d in files.items()}
        assets = [asset(n, d, (digests or {}).get(n)) for n, d in files.items()]
        self.release_list = [{"tag_name": tag, "assets": assets}]

    def _urlopen(self, req, timeout=0):
        return io.BytesIO(self.serve[req.full_url])

    def install(self, game: dict, client: str) -> FakeJob:
        job = FakeJob()
        with mock.patch.object(cc, "_http_json", lambda url: self.release_list), \
                mock.patch.object(cc.urllib.request, "urlopen", self._urlopen):
            self.clients._install(game, self.recipes[client], job)
        return job

    def skate(self) -> dict:
        return {"id": "steam:3354750", "provider": "steam", "title": "skate.", "installed": True,
                "install_path": "", "extra": {"appId": "3354750"}}

    def titanfall(self) -> dict:
        folder = Path(self.td.name) / "Titanfall2"
        (folder / "bin/x64_retail").mkdir(parents=True, exist_ok=True)
        (folder / "Titanfall2.exe").write_bytes(b"game")
        (folder / "bin/x64_retail/wsock32.dll").write_bytes(b"original")
        return {"id": "steam:1237970", "provider": "steam", "title": "Titanfall 2", "installed": True,
                "install_path": str(folder), "extra": {"appId": "1237970"}}

    def test_reskate_installs_in_its_own_folder_and_swaps_the_anticheat_launcher(self) -> None:
        game = self.skate()
        self.releases("20261215", {"ReSkateLauncher.exe": b"launcher", "ReSkate.dll": b"runtime",
                                   "ReSkateServer-20261215.zip": b"server"})
        job = self.install(game, "reskate")
        rec = self.clients.installed(game["id"])["reskate"]
        folder = Path(rec["dir"])
        self.assertTrue(folder.is_relative_to(self.ctx.paths.games / "community-clients"))
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["ReSkate.dll", "ReSkateLauncher.exe"])
        self.assertEqual(rec["version"], "20261215")
        self.assertTrue(rec["enabled"])
        self.assertEqual(job.updates[-1]["progress"], 1.0)

        spec = LaunchSpec(argv=["aurelia", "play", "3354750", "--script", "/w"])
        self.clients.apply(game, spec)
        self.assertEqual(spec.argv, ["aurelia", "play", "3354750", "--script", "/w"])   # Aurelia's %command%
        self.assertEqual(spec.command_rewrite,
                         {"replace": {"EAAntiCheat.GameServiceLauncher.exe": str(folder / "ReSkateLauncher.exe")}})
        self.assertTrue(spec.pointer)

        state = self.clients._state()
        state[game["id"]]["reskate"]["enabled"] = False
        self.clients._save(state)
        spec = LaunchSpec(argv=["x"])
        self.clients.apply(game, spec)
        self.assertEqual(spec.command_rewrite, {})                                     # off: the game as it is

        self.clients._remove(game, self.recipes["reskate"])
        self.assertFalse(folder.exists())
        self.assertEqual(self.clients.installed(game["id"]), {})

    def test_a_download_that_is_not_the_published_file_is_refused(self) -> None:
        game = self.skate()
        self.releases("1", {"ReSkateLauncher.exe": b"launcher", "ReSkate.dll": b"runtime"},
                      digests={"ReSkate.dll": "sha256:" + "0" * 64})
        with self.assertRaisesRegex(RpcError, "checksum"):
            self.install(game, "reskate")
        self.assertEqual(self.clients.installed(game["id"]), {})
        self.assertFalse((self.ctx.paths.games / "community-clients").exists())

    def test_northstar_overlays_and_removal_puts_the_game_back(self) -> None:
        game = self.titanfall()
        folder = Path(game["install_path"])
        self.releases("v1.31.16", {"Northstar.release.v1.31.16.zip": zipped({
            "NorthstarLauncher.exe": b"ns", "R2Northstar/Northstar.dll": b"dll",
            "R2Northstar/mods/Northstar.Client/mod.json": b"{}", "bin/x64_retail/wsock32.dll": b"proxy"})})
        self.install(game, "northstar")
        self.assertEqual((folder / "bin/x64_retail/wsock32.dll").read_bytes(), b"proxy")
        self.assertTrue((folder / "R2Northstar/Northstar.dll").is_file())
        rec = self.clients.installed(game["id"])["northstar"]
        self.assertEqual(rec["backups"], ["bin/x64_retail/wsock32.dll"])

        spec = LaunchSpec(argv=["proton", "run", str(folder / "Titanfall2.exe")], env={"WINEDLLOVERRIDES": "d3d9=n"})
        self.clients.apply(game, spec)
        self.assertEqual(spec.argv[-1], "-northstar")
        self.assertEqual(spec.env["WINEDLLOVERRIDES"], "d3d9=n;wsock32=n,b")

        # A mod the player added stays when Northstar goes.
        (folder / "R2Northstar/mods/Player.Mod").mkdir()
        (folder / "R2Northstar/mods/Player.Mod/mod.json").write_bytes(b"mine")
        self.clients._remove(game, self.recipes["northstar"])
        self.assertEqual((folder / "bin/x64_retail/wsock32.dll").read_bytes(), b"original")
        self.assertFalse((folder / "NorthstarLauncher.exe").exists())
        self.assertFalse((folder / "R2Northstar/Northstar.dll").exists())
        self.assertFalse((folder / "R2Northstar/mods/Northstar.Client").exists())
        self.assertTrue((folder / "R2Northstar/mods/Player.Mod/mod.json").is_file())
        self.assertFalse((folder / cc.BACKUP_DIR).exists())
        self.assertTrue((folder / "Titanfall2.exe").is_file())

    def test_an_archive_escaping_the_folder_is_refused(self) -> None:
        game = self.titanfall()
        self.releases("v1", {"Northstar.release.v1.zip": zipped({"../evil.dll": b"x"})})
        with self.assertRaisesRegex(RpcError, "cannot be unpacked"):
            self.install(game, "northstar")
        self.assertFalse((Path(self.td.name) / "evil.dll").exists())

    def test_game_json_carries_the_rewrite_for_the_wrapper(self) -> None:
        from mudosd.launcher import Launcher
        launcher = Launcher(self.ctx)
        launcher._write_game_file("g.scope", {"A": "1"}, {"append": {"Titanfall2.exe": ["-northstar"]}})
        data = json.loads(self.ctx.paths.game_file.read_text())
        self.assertEqual(data["rewrite"], {"append": {"Titanfall2.exe": ["-northstar"]}})
        launcher._write_game_file("g.scope", {"A": "1"})
        self.assertNotIn("rewrite", json.loads(self.ctx.paths.game_file.read_text()))


class LibraryRescue(unittest.TestCase):
    """skate. is behind EA Javelin; with ReSkate it is not dead."""

    def setUp(self) -> None:
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        root = Path(self.td.name)
        paths = Paths(home=root / "home", runtime=root / "run")
        paths.ensure()
        self.ctx = Context(paths=paths, db=Database(paths.database), rpc=RpcServer(paths.socket))
        self.ctx.library = Library(self.ctx, [])
        self.addCleanup(use_community_clients, None)
        self.ctx.db.sync_provider("steam", [
            {"key": "3354750", "title": "skate.", "platform": "windows", "installed": False,
             "extra": {"appId": "3354750", "unsupported": "EA Javelin refuses Linux.", "anticheat": "javelin"}},
            {"key": "1517290", "title": "Battlefield 2042", "platform": "windows", "installed": False,
             "extra": {"appId": "1517290", "unsupported": "EA Javelin refuses Linux.", "anticheat": "javelin"}},
        ])

    def listed(self) -> dict[str, dict]:
        return {g["id"]: g for g in self.ctx.library.rpc_list()}

    def test_without_recipes_both_are_unsupported(self) -> None:
        use_community_clients(None)
        shown = self.listed()
        self.assertEqual(shown["steam:3354750"]["unsupported"], "EA Javelin refuses Linux.")
        self.assertEqual(shown["steam:3354750"]["anticheat"], "javelin")
        self.assertEqual(shown["steam:3354750"]["communityClients"], [])

    def test_a_rescued_game_is_installable_and_says_how(self) -> None:
        clients = CommunityClients(self.ctx, load_recipes([REPO / "recipes"]))
        use_community_clients(clients)
        self.assertIs(COMMUNITY[0], clients)
        shown = self.listed()
        skate, bf = shown["steam:3354750"], shown["steam:1517290"]
        self.assertEqual(skate["unsupported"], "")
        self.assertEqual(skate["vanillaUnsupported"], "EA Javelin refuses Linux.")
        self.assertEqual([c["id"] for c in skate["communityClients"]], ["reskate"])
        self.assertFalse(skate["communityClients"][0]["installed"])
        self.assertEqual(skate["compat"]["tier"], "community")
        self.assertEqual(bf["unsupported"], "EA Javelin refuses Linux.")     # nothing rescues it
        self.assertEqual(bf["vanillaUnsupported"], "")

    def test_launch_without_the_client_says_to_install_it(self) -> None:
        use_community_clients(CommunityClients(self.ctx, load_recipes([REPO / "recipes"])))
        self.ctx.db.sync_provider("steam", [
            {"key": "3354750", "title": "skate.", "platform": "windows", "installed": True, "install_path": "/g",
             "extra": {"appId": "3354750", "unsupported": "EA Javelin refuses Linux."}}])
        import asyncio
        with self.assertRaisesRegex(RpcError, "Install ReSkate"):
            asyncio.run(self.ctx.library._launch("steam:3354750"))


if __name__ == "__main__":
    unittest.main()
