"""F17: what games share is queued once the library is built."""

import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd import prefetch  # noqa: E402


class Provider:
    def __init__(self, signed_in=True, library=None):
        self.signed_in = signed_in
        self.library = library

    async def available(self):
        return True, ""

    def has_credentials(self):
        return self.signed_in


class Jobs:
    def __init__(self):
        self.submitted = []

    def submit(self, game_id, title, kind, work):
        self.submitted.append((game_id, title, kind))


def make(tmp: Path, providers):
    ctx = SimpleNamespace(jobs=Jobs(), library=SimpleNamespace(providers=providers),
                          paths=SimpleNamespace(home=tmp, games=tmp / "Games"))
    return prefetch.Prefetch(ctx)


class PrefetchTest(unittest.TestCase):
    def run_queue(self, pf, proton=None, redists=(), umu="/usr/bin/umu-run", online=None):
        with mock.patch.object(prefetch.windows, "proton_dir", return_value=proton), \
                mock.patch.object(prefetch.windows, "umu_run", return_value=umu), \
                mock.patch.object(prefetch, "missing_redists", return_value=list(redists)), \
                mock.patch.object(prefetch, "wait_online", online or mock.AsyncMock(return_value=True)):
            asyncio.run(pf._queue())
        return [s[0] for s in pf.ctx.jobs.submitted]

    def test_queues_what_is_missing(self):
        tmp = Path(tempfile.mkdtemp())
        lib = tmp / "steam"
        (lib / "steamapps").mkdir(parents=True)
        (lib / "steamapps/appmanifest_1070560.acf").write_text("")
        pf = make(tmp, {"steam": Provider(library=lib), "epic": Provider(signed_in=False)})
        got = self.run_queue(pf, proton=None, redists=["vcrun2022"])
        self.assertEqual(got, ["steam:1391110", "steam:1628350", "umu:proton", "umu:redistributables"])
        self.assertTrue(all(kind == "setup" for _, _, kind in pf.ctx.jobs.submitted))

    def test_offline_queues_nothing_until_there_is_a_network(self):
        # Set up without internet, the first Home opened with "Proton for
        # Windows games: something went wrong" (UAT Q).
        pf = make(Path(tempfile.mkdtemp()), {"epic": Provider()})
        queued_while_offline = []

        async def online(host, timeout):
            if timeout == 0:
                return False
            queued_while_offline.append(len(pf.ctx.jobs.submitted))
            return True
        got = self.run_queue(pf, redists=["vcrun2022"], online=online)
        self.assertEqual(queued_while_offline, [0])
        self.assertEqual(got, ["umu:proton", "umu:redistributables"])

    def launch(self, online=True, fetched=None, runner=None, **game):
        pf = make(Path(tempfile.mkdtemp()), {})
        pf.ctx.mode = "console"
        pf.ctx.stages = []
        pf.ctx.launcher = SimpleNamespace(set_stage=lambda *a: pf.ctx.stages.append(a[0]))
        pf.ctx.runners = SimpleNamespace(default_runner=lambda: runner)
        self.fetch = mock.AsyncMock(return_value=fetched)
        with mock.patch.object(prefetch.windows, "umu_run", return_value="/usr/bin/umu-run"), \
                mock.patch.object(prefetch.windows, "ensure_proton", self.fetch), \
                mock.patch.object(prefetch, "wait_online", mock.AsyncMock(return_value=online)):
            asyncio.run(pf.before_launch({"provider": "epic", "platform": "windows", **game}))
        return pf.ctx.stages

    def test_a_windows_game_without_proton_offline_says_why(self):
        with self.assertRaisesRegex(prefetch.ProviderError, "need Proton.*Connect to the internet"):
            self.launch(online=False)
        self.fetch.assert_not_awaited()

    def test_a_windows_game_without_proton_online_fetches_it_and_says_so(self):
        self.assertEqual(self.launch(fetched=Path("/p")), ["Downloading Proton…"])
        with self.assertRaisesRegex(prefetch.ProviderError, "could not be downloaded"):
            self.launch(fetched=None)

    def test_other_games_start_offline_without_it(self):
        self.assertEqual(self.launch(online=False, platform="linux"), [])
        self.assertEqual(self.launch(online=False, runner={"id": "Proton 9"}), [])

    def test_xodus_offline_uses_installed_wine_fallback_or_refuses_without_any_runner(self):
        with mock.patch.object(prefetch.shutil, "which", return_value="/usr/bin/wine"):
            self.assertEqual(self.launch(online=False, provider="xodus"), [])
        self.fetch.assert_not_awaited()
        with mock.patch.object(prefetch.shutil, "which", return_value=None):
            with self.assertRaisesRegex(prefetch.ProviderError, "need Proton.*Connect to the internet"):
                self.launch(online=False, provider="xodus")
        self.fetch.assert_not_awaited()

    def test_nothing_when_all_there(self):
        tmp = Path(tempfile.mkdtemp())
        lib = tmp / "steam"
        (lib / "steamapps").mkdir(parents=True)
        for app, _ in prefetch.STEAM_RUNTIMES:
            (lib / f"steamapps/appmanifest_{app}.acf").write_text("")
        pf = make(tmp, {"steam": Provider(library=lib)})
        self.assertEqual(self.run_queue(pf, proton=tmp, redists=[]), [])

    def test_nobody_signed_in(self):
        tmp = Path(tempfile.mkdtemp())
        pf = make(tmp, {"steam": Provider(signed_in=False, library=tmp), "gog": Provider(signed_in=False)})
        self.assertEqual(self.run_queue(pf, proton=None, redists=["d3dx9"]), [])

    def test_missing_redists_reads_the_cache(self):
        cache = Path(tempfile.mkdtemp())
        (cache / "directx9").mkdir()
        (cache / "directx9" / "directx_Jun2010_redist.exe").write_bytes(b"x")
        (cache / "vcrun2022").mkdir()        # empty: not fetched
        self.assertEqual(prefetch.missing_redists(cache), ["vcrun2022", "d3dcompiler_47"])

    def test_directx_is_fetched_with_d3dx9_into_the_directx9_folder(self):
        # winetricks' directx9 verb is deprecated: with -q it fetches nothing.
        cache = Path(tempfile.mkdtemp())
        self.assertIn("d3dx9", prefetch.missing_redists(cache))
        self.assertNotIn("directx9", prefetch.missing_redists(cache))
        (cache / "directx9").mkdir()
        (cache / "directx9" / "directx_Jun2010_redist.exe").write_bytes(b"x")
        self.assertNotIn("d3dx9", prefetch.missing_redists(cache))

    def test_wait_online_gives_up_when_nothing_resolves(self):
        async def run():
            loop = asyncio.get_running_loop()
            with mock.patch.object(loop, "getaddrinfo", side_effect=OSError("no network")), \
                    mock.patch("mudosd.prefetch.asyncio.sleep", new=mock.AsyncMock()):
                return await prefetch.wait_online(timeout=0)
        self.assertFalse(asyncio.run(run()))


if __name__ == "__main__":
    unittest.main()
