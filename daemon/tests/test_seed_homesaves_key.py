"""B12: Home Saves from a seed needs no password: Mudos Desktop makes the
console a key and puts it on the server; the console installs it and turns
Home Saves on once the server answers."""

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd import homesaves, seed  # noqa: E402
from mudosd.rpc import RpcError  # noqa: E402


class Db:
    def __init__(self):
        self.values = {}

    def setting(self, k, d=None):
        return self.values.get(k, d)

    def set_setting(self, k, v):
        self.values[k] = v


def make_ctx(tmp: Path):
    paths = SimpleNamespace(config=tmp / "config", games=tmp / "games", libexec=tmp / "libexec",
                            provider_config=lambda p: tmp / "config" / p)
    ctx = SimpleNamespace(paths=paths, db=Db())
    ctx.saves = SimpleNamespace(home=homesaves.HomeSaves(ctx))
    return ctx


KEY = {"key": "-----BEGIN OPENSSH PRIVATE KEY-----\nabc\n-----END OPENSSH PRIVATE KEY-----\n",
       "publicKey": "ssh-ed25519 AAAAC3Nz mudos-console 2026-12-15",
       "knownHosts": "margaret ssh-ed25519 AAAAHOST\n"}


class SeedKeyTest(unittest.TestCase):
    def test_payload_carries_key_only_when_given(self):
        self.assertNotIn("consoleKey", seed.build_seed_payload(homesaves_host="h")["homesaves"])
        p = seed.build_seed_payload(homesaves_host="h", homesaves_key=KEY)
        self.assertEqual(p["homesaves"]["consoleKey"]["publicKey"], KEY["publicKey"])

    def test_apply_installs_key_and_finishes(self):
        tmp = Path(tempfile.mkdtemp())
        ctx = make_ctx(tmp)
        f = tmp / "mudos-seed.json"
        f.write_text(json.dumps(seed.build_seed_payload(homesaves_host="margaret", homesaves_user="me",
                                                        homesaves_path="mudos-saves", homesaves_key=KEY)))
        calls = []

        async def set_up(host, user, password, folder):
            calls.append((host, user, password, folder))
            ctx.saves.home.dir.joinpath("settings.json").write_text(json.dumps({"on": True, "host": host}))
            return {}

        async def run():
            with mock.patch.object(ctx.saves.home, "set_up", side_effect=set_up):
                r = await seed.SeedService(ctx).rpc_apply_file(str(f))
                for _ in range(20):
                    await asyncio.sleep(0)
            return r

        r = asyncio.run(run())
        self.assertIn("homesaves-key", r["applied"])
        home = ctx.saves.home
        self.assertEqual(home.key.read_text(), KEY["key"])
        self.assertEqual(oct(home.key.stat().st_mode & 0o777), "0o600")
        self.assertEqual(home.known_hosts.read_text(), KEY["knownHosts"])
        self.assertEqual(calls, [("margaret", "me", "", "mudos-saves")])   # no password

    def test_finish_retries_until_the_server_answers(self):
        tmp = Path(tempfile.mkdtemp())
        home = make_ctx(tmp).saves.home
        home.dir.mkdir(parents=True)
        (home.dir / "settings.json").write_text(json.dumps({"host": "margaret", "port": 2222, "user": "me"}))
        tries = []

        async def set_up(host, user, password, folder):
            tries.append(host)
            if len(tries) < 3:
                raise RpcError("Nothing answered at margaret.")
            return {}

        with mock.patch.object(home, "set_up", side_effect=set_up):
            self.assertTrue(asyncio.run(home.finish_from_seed(attempts=5, wait=0)))
        self.assertEqual(tries, ["margaret:2222"] * 3)

    def test_mint_needs_home_saves_on(self):
        home = make_ctx(Path(tempfile.mkdtemp())).saves.home
        with self.assertRaises(RpcError):
            asyncio.run(home.mint_console_key())

    def test_mint_adds_a_restricted_key_with_own_access(self):
        tmp = Path(tempfile.mkdtemp())
        home = make_ctx(tmp).saves.home
        home.dir.mkdir(parents=True)
        home.key.write_text("own")
        home.known_hosts.write_text("margaret ssh-ed25519 HOST\n")
        (home.dir / "settings.json").write_text(json.dumps({"on": True, "host": "margaret", "port": 22, "user": "me"}))
        ran = []

        async def run(argv, **kw):
            ran.append(argv)
            if argv[0] == "ssh-keygen":
                out = Path(argv[argv.index("-f") + 1])
                out.write_text("PRIVATE\n")
                out.with_suffix(".pub").write_text("ssh-ed25519 NEWKEY mudos-console\n")
            return ""

        with mock.patch.object(homesaves.procutil, "run", side_effect=run):
            got = asyncio.run(home.mint_console_key())
        self.assertEqual(got["key"], "PRIVATE\n")
        self.assertEqual(got["knownHosts"], "margaret ssh-ed25519 HOST\n")
        ssh = ran[1]
        self.assertEqual(ssh[:3], ["ssh", "-i", str(home.key)])
        self.assertIn("BatchMode=yes", ssh)
        self.assertIn("restrict ssh-ed25519 NEWKEY", ssh[-1])
        self.assertNotEqual(got["key"], "own")       # its own key, not this machine's


if __name__ == "__main__":
    unittest.main()
