"""Sign-ins stay out of the journal, error messages and exported log bundles.
Every secret here is made up."""

from __future__ import annotations

import asyncio
import io
import logging
import sys
import tarfile
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "desktop"))

from mudos_desktop.signin_logic import safe_text

from mudosd import launcher, procutil, redact, remote, rpc
from mudosd.paths import Paths
from mudosd.providers import ea, gog, ubisoft
from mudosd.providers.base import ProviderError

LONG = "aB3dE6gH9jK2mN5pQ8sT1vW4yZ7bC0eF3hI6kL9n"


class Redact(unittest.TestCase):
    def test_secrets_go(self):
        for text in (
            "GET https://user:s3cret@auth.example/token?client_id=1&code=s3cret&x=1#s3cret",
            '{"access_token": "s3cret", "expires_in": 3600}', "{'ticket': 's3cret'}", r'{\"refresh_token\": \"s3cret\"}',
            "optima-cli login --ticket s3cret --session-id s3cret", "game.exe -password s3cret +rcon_password s3cret",
            "password=s3cret", "psk = s3cret", "Set-Cookie: remid=s3cret; Path=/", "password: s3cret42",
            "Authorization: Bearer s3cret-s3cret", "Authorization: ubi_v1 t=s3cret/s3cret=",
            "GET /send/s3cret_s3cret HTTP/1.1", "GET /send/s3cret HTTP/1.1",
        ):
            with self.subTest(text=text):
                self.assertNotIn("s3cret", redact.redact(text))
        self.assertNotIn("player", redact.redact("signed in as player.one+x@mail.example.com."))
        self.assertNotIn(LONG, redact.redact(f"got {LONG} back"))
        self.assertNotIn("abc", redact.redact("eyJhbGci.eyJzabc.abc"))
        key = "-----BEGIN OPENSSH PRIVATE KEY-----\nabc\n-----END OPENSSH PRIVATE KEY-----\nafter"
        self.assertEqual(redact.redact(key), "<hidden>\nafter")

    def test_launch_lines_of_an_earlier_version(self):
        start = "Dec 24 12:00:00.1 mudos python3[7]: INFO mudosd.launcher: launch "
        for argv in (["game", "+password", "s3cret"], ["game", "it's [s3cret]", '"s3cret"'], ["g", "a] (cwd=/s3cret"]):
            for args in (repr(argv), repr(argv)[:-1], repr(argv) + " (cwd=/games)"):
                with self.subTest(args=args):
                    line = redact.redact(f"{start}emulation:snes/A: B [U].sfc: {args}\n")
                    self.assertNotIn("s3cret", line)
                    self.assertTrue(line.startswith(start + "emulation:snes/A: B"), line)
                    self.assertTrue(line.endswith("\n"))
        self.assertEqual(redact.redact(f"{start}steam:1: ['game', '-login', 's3cret'] (cwd=/games/A [x])"),
                         f"{start}steam:1: <hidden> (cwd=/games/A [x])")
        self.assertEqual(redact.redact(f"{start}detached steam:1: ['steam', 's3cret']"), f"{start}detached steam:1: <hidden>")
        self.assertNotIn("s3cret", redact.redact("ignoring malformed launchArgs for steam:1 (-login 's3cret): No closing"))
        new = start + "steam:1: umu-run, 3 arguments (cwd=/games/A)"
        self.assertEqual(redact.redact(new), new)

    def test_a_code_outside_an_address(self):
        self.assertEqual(redact.redact("refused code=ab12 today"), "refused code=<hidden> today")
        for text in ("Main process exited, code=killed, status=9/KILL", "code=exited, status=1", "code=404", "code=ENOENT",
                     "code=0xc0000005", "status_code=404"):
            self.assertEqual(redact.redact(text), text)

    def test_what_a_bug_report_needs_stays(self):
        for text in (
            "Started mudos-helper@remote-on.service", "user@1000.service: Failed", "Wrong password: try again",
            "/home/mudos/.local/share/Steam/steamapps/common/Half-Life 2/hl2.exe", "GE-Proton11-19-x86_64",
            "_ZN4llvm15SmallVectorImplIPNS_5ValueEE6insertI1ABCDEFGH", "commit " + "1cf4bc9e" * 5,
            "amdgpu: ring gfx_0.0.0 timeout, signaled seq=11, emitted seq=12", "error code: 0xc0000005",
            "install of epic:9f8e7d6c5b4a39281706f5e4d3c2b1a0 failed", "steam://rungameid/570",
            "Could not reach https://api.example.com/v1/games", "Token refresh failed (HTTP 401)",
        ):
            with self.subTest(text=text):
                self.assertEqual(redact.redact(text), text)

    def test_the_service_log(self):
        out = io.StringIO()
        handler = logging.StreamHandler(out)
        handler.setFormatter(redact.Formatter("%(message)s"))
        log = logging.Logger("fake")
        log.addHandler(handler)
        try:
            raise ValueError("no answer from https://auth.example/x?ticket=s3cret")
        except ValueError:
            log.exception("sign-in of %s", "player@mail.example.com")
        self.assertIn("no answer from https://auth.example/x", out.getvalue())
        self.assertNotIn("s3cret", out.getvalue())
        self.assertNotIn("player@", out.getvalue())

    def test_errors_for_the_player(self):
        err = procutil.CommandError(["tool"], 1, 'refused: {"token": "s3cret"}')
        self.assertNotIn("s3cret", str(err) + err.output)
        self.assertNotIn("s3cret", str(rpc._error(1, -1, "https://x.example/?code=s3cret")))

    def test_webkits_own_words(self):
        self.assertEqual(safe_text("Could not load “https://x.example/cb?code=s3cret”: refused"),
                         "Could not load “https://x.example/cb refused")
        self.assertEqual(safe_text("Load failed: timed out"), "Load failed: timed out")


class NotWrittenAtAll(unittest.TestCase):
    def test_a_launch_names_the_game_not_its_arguments(self):
        shown = launcher._program(["/usr/bin/umu-run", "/games/My Game.exe", "-login", "s3cret.exe"])
        self.assertEqual(shown, "umu-run, 3 arguments")
        self.assertEqual(launcher._program(["/games/a/run", "s3cret"]), "run, 1 argument")
        self.assertEqual(launcher._program([]), "")

    def test_a_refused_ubisoft_sign_in(self):
        provider = ubisoft.UbisoftProvider.__new__(ubisoft.UbisoftProvider)
        with mock.patch.object(ubisoft, "parse_ubisoft_capture", return_value={"ticket": "s3cret", "sessionId": ""}), \
             mock.patch.object(provider, "_run_optima", mock.AsyncMock(return_value=(1, "", "bad ticket s3cret"))), \
             self.assertLogs("mudosd", "WARNING") as logs, self.assertRaises(ProviderError) as caught:
            asyncio.run(provider.sign_in_complete("x"))
        self.assertNotIn("s3cret", str(caught.exception) + "".join(logs.output))

    def test_ea_says_what_to_do_and_nothing_it_was_given(self):
        self.assertIn("still open", ea._signin_failure("Error: Address in use (os error 98) s3cret", 1))
        self.assertIn("Wait a few minutes", ea._signin_failure("HTTP 429 s3cret", 1))
        with self.assertLogs("mudosd", "WARNING") as logs:
            shown = ea._signin_failure("panicked: remid s3cret code=s3cret", 101)
        self.assertEqual(shown, "EA sign-in did not finish (error 101). Please try again.")
        self.assertNotIn("s3cret", "".join(logs.output))

    def test_gogs_answer(self):
        provider = gog.GogProvider.__new__(gog.GogProvider)
        failed = procutil.CommandError(["gogdl"], 1, "answered s3cret")
        with mock.patch.object(gog.GogProvider, "_cli", return_value=["gogdl"]), \
             mock.patch.object(gog.procutil, "run", mock.AsyncMock(side_effect=failed)), \
             mock.patch.object(gog, "_gog_answers", return_value=True), \
             self.assertLogs("mudosd", "WARNING") as logs, self.assertRaises(ProviderError) as caught:
            asyncio.run(provider._fetch_token())
        self.assertNotIn("s3cret", str(caught.exception) + "".join(logs.output))


class Bundle(unittest.IsolatedAsyncioTestCase):
    async def test_an_exported_bundle_has_no_sign_ins_or_names(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name) / "mudos"
        paths = Paths(home=home, runtime=home / "run")
        paths.ensure()

        def store(name, answer):
            return SimpleNamespace(name=name, needs_account=True, account=mock.AsyncMock(**answer))
        providers = {"steam": store("Steam", {"return_value": {"name": "FakePlayer77"}}),
                     "epic": store("Epic", {"side_effect": ProviderError("offline")}),
                     "gog": store("GOG", {"return_value": {"name": "GOG"}}),       # signed in, name unknown
                     "xodus": store("Xbox", {"return_value": None})}
        ctx = SimpleNamespace(paths=paths, rpc=SimpleNamespace(notify=lambda *_: None),
                              library=SimpleNamespace(providers=providers))
        service = remote.RemoteAccess(ctx)
        journal = ("aurelia: logged on as FakePlayer77\nGOG and Steam: ready\n"
                   "game: https://x.example/cb?code=s3cret\nmudos player@mail.example.com\n").encode() + b"\xff\n"
        with mock.patch.object(remote, "_capture", mock.AsyncMock(return_value=journal)), \
             mock.patch.object(service, "_sshd_active", mock.AsyncMock(return_value=False)):
            saved = (await service.rpc_export_logs())["saved"]
        with tarfile.open(paths.games / "logs" / saved) as tar:
            texts = [tar.extractfile(m).read().decode() for m in tar.getmembers()]
        self.assertGreater(len(texts), 5)
        for text in texts:
            self.assertEqual(text.splitlines()[:4], ["aurelia: logged on as <account>", "GOG and Steam: ready",
                                                     "game: https://x.example/cb", "mudos <e-mail>"])

    def test_names_only_where_someone_signs_in(self):
        head = "Dec 24 12:00:00.123456 mudos "

        def shown(text, names=frozenset()):
            return remote._redact_file((head + text + "\n").encode(), set(names)).decode()[len(head):-1]
        # With no store in reach, from what the line says.
        for text, want in (
            ("aurelia[7]: logged on as FakePlayer77", "aurelia[7]: logged on as <account>"),
            ("x: signed in as Fake Player with a saved login", "x: signed in as <account> with a saved login"),
            ("python3[1]: Steam client sign-in approved for fakeplayer; starting it",
             "python3[1]: Steam client sign-in approved for <account>; starting it"),
            ('x: {"account_name": "Fake Player", "n": 1}', 'x: {"account_name": <account>, "n": 1}'),
        ):
            self.assertEqual(shown(text), want)
        # A name that is also a common word.
        for text in ("kernel: amdgpu: ring timeout", "systemd[1]: kernel module loaded",
                     "gamescope[9]: vblank from kernel"):
            self.assertEqual(shown(text, {"kernel"}), text)
        self.assertEqual(shown("kernel: account kernel is offline", {"kernel"}), "kernel: account <account> is offline")

    def test_a_hostile_line_does_not_hang_it(self):
        started = time.monotonic()
        for line in ("a-" * 50_000, "token" * 20_000, "x@" + "a." * 50_000, "a://" + "b" * 100_000, "A1" * 50_000,
                     '"token": "' * 10_000, "password=" * 10_000):
            redact.redact(line)
            remote._redact_file(line.encode(), {"name"})
        for line in ("logged in as " * 5_000, "account name " * 5_000, "signed in as " + "a " * 50_000):
            remote._redact_file(line.encode(), {"name"})
        self.assertLess(time.monotonic() - started, 5)


if __name__ == "__main__":
    unittest.main()
