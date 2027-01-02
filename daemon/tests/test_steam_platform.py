"""Steam installs: the native build when the game has one (as Steam does), the
player's per-game choice first; Windows by name when there is no Linux build."""
import asyncio
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd.providers.base import ProviderError  # noqa: E402
from mudosd.providers.steam import SteamProvider  # noqa: E402

GAME = {"extra": {"appId": "1262060"}, "title": "Battle Ram"}


def provider(errors, *, platforms=None, preference=None, forced_proton=None, picked=None, sizes=None):
    """`platforms`: the store's list (None: no info, Aurelia picks);
    `preference`: Aurelia's per-game platform; `picked`: the build chosen on
    Mudos's install screen."""
    p = SteamProvider.__new__(SteamProvider)
    chosen = {"steam:" + GAME["extra"]["appId"]: picked} if picked else {}
    p.ctx = mock.Mock()
    p.ctx.db.setting = lambda key, default=None: chosen if key == "install_platform" else default
    p.ctx.launcher.current = None
    p._ensure_ready = mock.AsyncMock()
    p.client_close = mock.AsyncMock()
    calls = []

    async def json_(*args, **kw):
        if args[:2] == ("config", "game"):
            return {"platform_preference": preference, "forced_proton_version": forced_proton}
        if args[0] == "info":
            if platforms is None:
                raise ProviderError("no store info")
            return {"platforms": platforms}
        if args[0] == "install":     # --dry-run: what Steam would send
            size = (sizes or {}).get(args[-1], 0)
            if size is None:
                raise ProviderError("timed out")
            return {"download_size": size}
        raise AssertionError(args)
    p._json = json_

    async def install(app_id, job, *opts):
        calls.append(opts)
        if errors:
            err = errors.pop(0)
            if err:
                raise ProviderError(err)
    p._install = install
    return p, calls


class PlatformTest(unittest.TestCase):
    def test_no_linux_depots_falls_back_to_windows(self):
        p, calls = provider(["Valve's client would swap it", "No native Linux depots found. This game may only support Windows (Proton)."])
        asyncio.run(p.install(GAME, mock.Mock()))
        self.assertEqual(calls, [(), ("--platform", "linux"), ("--platform", "windows")])

    def test_linux_build_when_steam_expects_it(self):
        p, calls = provider(["Valve's client would swap it", None])
        asyncio.run(p.install(GAME, mock.Mock()))
        self.assertEqual(calls, [(), ("--platform", "linux")])

    def test_other_errors_are_not_retried(self):
        p, calls = provider(["Not enough space"])
        with self.assertRaises(ProviderError):
            asyncio.run(p.install(GAME, mock.Mock()))
        self.assertEqual(calls, [()])



class NativeByDefaultTest(unittest.TestCase):
    """Aurelia alone picks Windows for every game; Mudos asks for the Linux
    build of a game that has one."""

    def test_game_with_a_linux_version_installs_linux(self):
        p, calls = provider([None], platforms=["Windows", "macOS", "Linux"])   # FEZ
        asyncio.run(p.install(GAME, mock.Mock()))
        self.assertEqual(calls, [("--platform", "linux")])

    def test_a_game_listed_for_windows_only_stays_windows(self):
        p, calls = provider(["Steam is running and would swap app 252950's Windows build for its Linux build", None],
                            platforms=["Windows"])       # Rocket League: an abandoned Linux build
        asyncio.run(p.install(GAME, mock.Mock()))
        self.assertEqual(calls, [("--platform", "windows")] * 2)
        p.client_close.assert_awaited_once()

    def test_listed_linux_without_depots_installs_windows(self):
        p, calls = provider(["No native Linux depots found. This game may only support Windows (Proton)."],
                            platforms=["Windows", "Linux"])      # Battle Ram
        asyncio.run(p.install(GAME, mock.Mock()))
        self.assertEqual(calls, [("--platform", "linux"), ("--platform", "windows")])

    def test_players_choice_of_windows_wins(self):
        p, calls = provider([None], platforms=["Windows", "Linux"], preference="windows")
        asyncio.run(p.install(GAME, mock.Mock()))
        self.assertEqual(calls, [("--platform", "windows")])

    def test_players_choice_of_linux_wins(self):
        p, calls = provider([None], platforms=["Windows"], preference="Linux")
        asyncio.run(p.install(GAME, mock.Mock()))
        self.assertEqual(calls, [("--platform", "linux")])

    def test_proton_pinned_to_the_game_means_windows(self):
        p, calls = provider([None], platforms=["Windows", "Linux"], forced_proton="GE-Proton11-17")
        asyncio.run(p.install(GAME, mock.Mock()))
        self.assertEqual(calls, [("--platform", "windows")])

    def test_other_errors_with_a_platform_are_not_retried(self):
        p, calls = provider(["Not enough space"], platforms=["Linux"])
        with self.assertRaises(ProviderError):
            asyncio.run(p.install(GAME, mock.Mock()))
        self.assertEqual(calls, [("--platform", "linux")])

    def test_linux_to_windows_swap_retries_windows(self):
        p, calls = provider(
            ["Steam is running and would swap app 40800's native build for its Windows build", None],
            platforms=["Windows", "Linux"],
        )
        asyncio.run(p.install(GAME, mock.Mock()))
        self.assertEqual(calls, [("--platform", "linux"), ("--platform", "windows")])

    def test_windows_to_linux_swap_retries_linux(self):
        p, calls = provider(
            ["Steam is running and would swap app 1262060's Windows build for its Linux build", None],
            platforms=["Windows", "Linux"],
            preference="windows",
        )
        asyncio.run(p.install(GAME, mock.Mock()))
        self.assertEqual(calls, [("--platform", "windows"), ("--platform", "linux")])

    def test_swap_loop_terminates(self):
        p, calls = provider(
            [
                "would swap for its Windows build",
                "would swap for its Linux build",
            ],
            platforms=["Windows", "Linux"],
        )
        with self.assertRaises(ProviderError):
            asyncio.run(p.install(GAME, mock.Mock()))
        self.assertEqual(calls, [("--platform", "linux"), ("--platform", "windows")])


class InstallScreenChoiceTest(unittest.TestCase):
    def test_picked_windows_beats_native_default(self):
        p, calls = provider([None], platforms=["windows", "linux"], picked="windows")
        asyncio.run(p.install(GAME, mock.Mock()))
        self.assertEqual(calls, [("--platform", "windows")])

    def test_picked_linux(self):
        p, calls = provider([None], platforms=["windows", "linux"], preference="windows", picked="linux")
        asyncio.run(p.install(GAME, mock.Mock()))
        self.assertEqual(calls, [("--platform", "linux")])

    def test_picked_windows_is_kept_when_steam_would_swap_it(self):
        swap = "Steam is running and would swap app 252950's Windows build for its Linux build"
        p, calls = provider([swap, None], platforms=["windows", "linux"], picked="windows")
        asyncio.run(p.install(GAME, mock.Mock()))
        self.assertEqual(calls, [("--platform", "windows")] * 2)
        p.client_close.assert_awaited_once()

        p, calls = provider([swap], platforms=["windows"], picked="windows")
        p.ctx.launcher.current = {"gameId": "steam:620"}      # Steam is not closed under a game
        with self.assertRaisesRegex(ProviderError, "Quit the game"):
            asyncio.run(p.install(GAME, mock.Mock()))
        p.client_close.assert_not_awaited()

    def test_builds_are_those_steam_can_send(self):
        for listed, sizes, want in (
            (["Windows", "Linux", "macOS"], {"linux": 5, "windows": 9}, ["linux", "windows"]),
            (["Windows"], {"linux": 5, "windows": 9}, ["windows", "linux"]),     # Rocket League
            (["Windows", "Linux"], {"linux": 0, "windows": 9}, ["windows"]),     # Battle Ram
            (["Windows"], {"windows": 9}, ["windows"]),
            (["Windows", "Linux"], {"linux": None, "windows": None}, ["linux", "windows"]),   # no answer: the store's word
            (None, {"linux": 5, "windows": 9}, ["linux", "windows"]),
        ):
            with self.subTest(listed=listed, sizes=sizes):
                p, _ = provider([], platforms=listed, sizes=sizes)
                self.assertEqual(asyncio.run(p.builds(GAME)), want)


if __name__ == "__main__":
    unittest.main()
