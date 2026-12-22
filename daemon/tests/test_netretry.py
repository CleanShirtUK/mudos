"""P18: store downloads try again after a passing network fault."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from mudosd import netretry, procutil


class TransientTest(unittest.TestCase):
    def test_network_faults(self):
        for text in ("Error: timed out waiting for a Demux response",
                     "NEXUS_XBOX_AUTH_DIAGNOSTIC_V1 xbox-user-timeout 0 00000000",
                     "<urlopen error [Errno -3] Temporary failure in name resolution>",
                     "error sending request for url (https://xsts.auth.xboxlive.com/)",
                     "Connection reset by peer"):
            self.assertTrue(netretry.transient(text), text)

    def test_not_network_faults(self):
        for text in ("Error: not enough free space", "HTTP 429 Too Many Requests: timed out",
                     "not logged in", "", "Error: game not in your owned games"):
            self.assertFalse(netretry.transient(text), text)


class XodusRetryTest(unittest.IsolatedAsyncioTestCase):
    async def _install(self, first_output: str):
        from mudosd.jobs import Job
        from mudosd.providers import xodus
        td = Path(tempfile.mkdtemp())
        p = xodus.XodusProvider.__new__(xodus.XodusProvider)
        p._exe_override = "/usr/bin/xodus-cli"
        db = mock.MagicMock()
        p.ctx = SimpleNamespace(db=db)
        p._auth = lambda: {"market": "GB"}
        tries = []

        async def stream(argv, on_line, **kw):
            tries.append(argv[1])
            if len(tries) == 1:
                raise procutil.CommandError(argv, 1, first_output)
            (Path(argv[3]) / ".xodus-streaming.msixvc").write_bytes(b"")
        game = {"id": "xodus:9PK087LNGJC5", "key": "9PK087LNGJC5", "title": "Balatro",
                "extra": {"productId": "9PK087LNGJC5", "contentId": "c0ffee"}}
        err = None
        with mock.patch.object(netretry, "PAUSES", (0.0, 0.0)), \
                mock.patch.object(xodus.procutil, "stream", side_effect=stream):
            try:
                await p.install(game, Job(game_id=game["id"], title="Balatro", kind="install"), install_root=td)
            except Exception as e:  # noqa: BLE001
                err = e
        return tries, err

    async def test_an_xbox_auth_timeout_is_tried_again(self):
        tries, err = await self._install("NEXUS_XBOX_AUTH_DIAGNOSTIC_V1 xbox-user-timeout 0 00000000\n"
                                         "Xbox authentication request failed. Check your connection and sign-in.")
        self.assertIsNone(err)
        self.assertEqual(tries, ["streaming", "streaming"])

    async def test_another_failure_is_not(self):
        tries, err = await self._install("license denied")
        self.assertIsInstance(err, procutil.CommandError)
        self.assertEqual(len(tries), 1)


if __name__ == "__main__":
    unittest.main()
