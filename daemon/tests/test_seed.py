"""The PIN-encrypted accounts bundle (mudos-accounts.enc): Mudos Desktop
collects the sign-ins from its staging home, the console unlocks them with
the PIN once, writes each where its provider reads it and deletes the bundle."""

import asyncio
import base64
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd import seed  # noqa: E402
from mudosd import seed_accounts as sa

FAST_N = 2 ** 10   # scrypt cost for tests only


class Db:
    def __init__(self):
        self.values = {}

    def setting(self, k, d=None):
        return self.values.get(k, d)

    def set_setting(self, k, v):
        self.values[k] = v


def make_ctx(home: Path):
    config = home / ".config/mudos"
    paths = SimpleNamespace(home=home, config=config, games=home / "Games",
                            provider_config=lambda p: config / "providers" / p)
    refreshed = []
    library = SimpleNamespace(providers={"epic": 1, "gog": 1, "xodus": 1}, refresh=refreshed.append)
    ctx = SimpleNamespace(paths=paths, db=Db(), library=library, refreshed=refreshed)
    ctx.seed = seed.SeedService(ctx)
    return ctx


USER_REG = """WINE REGISTRY Version 2
;; All keys relative to \\\\User\\\\S-1-5-21-0-0-0-1000

#arch=win64

[Software\\\\Blizzard Entertainment\\\\Battle.net\\\\Identity] 1797765292
#time=1dd
"Mode"=dword:00000001

[Software\\\\Blizzard Entertainment\\\\Battle.net\\\\UnifiedAuth] 1797765292
#time=1dd8bfea8914c7e
"WebToken"="secret-web-token"
"Account"="12345"

[Software\\\\Wine] 1797765292
"Version"="win10"
"""

SYSTEM_REG = """WINE REGISTRY Version 2

[Software\\\\Microsoft\\\\Cryptography] 1797275375
#time=1dd8bfea8914c7e
"MachineGuid"="e253629b-5bfb-4c1c-a1f2-d5695d89aca8"

[Software\\\\Microsoft\\\\Windows NT] 1
"""

# A token as Wine writes one: 186 bytes over eight lines (B38).
TOKEN = bytes((i * 37 + 11) % 256 for i in range(186))


def wrapped_token(name: str = "0123456789abcdef0123456789abcdef01234567", data: bytes = TOKEN) -> list[str]:
    lines, line = [], f'"{name}"=hex:'
    for i, byte in enumerate(data):
        line += f"{byte:02x}" + ("," if i + 1 < len(data) else "")
        if len(line) > 76 and i + 1 < len(data):
            lines.append(line + "\\")
            line = "  "
    return [*lines, line]


def signed_in_home(home: Path) -> None:
    """A staging home signed in to a few stores and both launcher runtimes."""
    cfg = home / ".config/mudos"
    (cfg / "providers/epic").mkdir(parents=True)
    (cfg / "providers/epic/user.json").write_text('{"refresh_token": "epic"}')
    (cfg / "providers/gog").mkdir(parents=True)
    (cfg / "providers/gog/auth.json").write_text('{"gog": 1}')
    (cfg / "providers/ubisoft").mkdir(parents=True)
    (cfg / "providers/ubisoft/auth.json").write_text('{"ubi": 1}')
    (home / ".local/share/optima").mkdir(parents=True)
    (home / ".local/share/optima/auth.toml").write_text('ticket = "x"\n')
    (cfg / "providers/xodus").mkdir(parents=True)
    (cfg / "providers/xodus/auth.json").write_text('{"x": 1}')
    (home / ".config/mudos/discord").mkdir(parents=True)
    (home / ".config/mudos/discord/token.json").write_text('{"d": 1}')
    ubi = home / ".local/share/optima/connect-prefix"
    lg = ubi / "drive_c/users/steamuser/AppData/Local/Ubisoft Game Launcher"
    lg.mkdir(parents=True)
    (lg / "ConnectSecureStorage.dat").write_bytes(b"\x01\x02storage")
    (lg / "settings.yaml").write_text("a: 1\n")
    (lg / "user.vdat").write_bytes(b"names key-a")
    (lg / "store").mkdir()
    (lg / "store/0a1b.bin").write_bytes(b"key-a")
    (lg / "store/2c3d.bin").write_bytes(b"key-b")
    (ubi / "system.reg").write_text(SYSTEM_REG)
    bn = home / "Games/prefixes/battlenet-client"
    (bn / "drive_c/users/steamuser/AppData/Roaming/Battle.net").mkdir(parents=True)
    (bn / "drive_c/users/steamuser/AppData/Roaming/Battle.net/Battle.net.config").write_text("{}")
    (bn / "user.reg").write_text(USER_REG)


class CryptoTest(unittest.TestCase):
    def test_round_trip_and_wrong_pin(self):
        payload = {"version": 1, "accounts": {"epic": {"files": {"config:x": "eA=="}}}}
        data = sa.encrypt_bundle(payload, "012345", n=FAST_N)
        # Quoted: the random ciphertext itself can end in eA== (1 run in ~4000).
        self.assertNotIn(b'"eA=="', data)
        self.assertNotIn(b"config:x", data)
        self.assertEqual(sa.bundle_header(data)["accounts"], ["epic"])
        self.assertEqual(sa.decrypt_bundle(data, "012345"), payload)
        with self.assertRaises(sa.BadPin):
            sa.decrypt_bundle(data, "012346")

    def test_header_is_authenticated(self):
        data = sa.encrypt_bundle({"accounts": {"epic": {}}}, "111111", n=FAST_N)
        doc = json.loads(data)
        doc["header"]["accounts"] = ["epic", "gog"]
        with self.assertRaises(sa.BadPin):
            sa.decrypt_bundle(json.dumps(doc).encode(), "111111")

    def test_pin_must_be_six_digits(self):
        self.assertTrue(sa.valid_pin(sa.new_pin()))
        for bad in ("12345", "1234567", "12a456", ""):
            self.assertFalse(sa.valid_pin(bad))
        with self.assertRaises(ValueError):
            sa.encrypt_bundle({}, "123")

    def test_default_cost_is_scrypt_2_17(self):
        data = sa.encrypt_bundle({"accounts": {}}, "123456")
        self.assertEqual(sa.bundle_header(data)["kdf"]["n"], 2 ** 17)


class RegistryTest(unittest.TestCase):
    def test_section_read_and_replace(self):
        body = sa.reg_section(USER_REG, sa.UNIFIED_AUTH_KEY)
        self.assertIn('"WebToken"="secret-web-token"', body)
        fresh = USER_REG.replace('"WebToken"="secret-web-token"\n"Account"="12345"\n', "")
        out = sa.set_reg_section(fresh, sa.UNIFIED_AUTH_KEY, ['"WebToken"="new"'])
        self.assertEqual(sa.reg_section(out, sa.UNIFIED_AUTH_KEY), ['"WebToken"="new"'])
        self.assertEqual(sa.reg_section(out, r"Software\Wine"), ['"Version"="win10"'])
        self.assertEqual(out.count("UnifiedAuth]"), 1)

    def test_section_added_when_missing(self):
        out = sa.set_reg_section("WINE REGISTRY Version 2\n", sa.UNIFIED_AUTH_KEY, ['"A"="1"'])
        self.assertIn("[Software\\\\Blizzard Entertainment\\\\Battle.net\\\\UnifiedAuth]", out)
        self.assertEqual(sa.reg_section(out, sa.UNIFIED_AUTH_KEY), ['"A"="1"'])

    def test_machine_guid(self):
        self.assertEqual(sa.machine_guid(SYSTEM_REG), "e253629b-5bfb-4c1c-a1f2-d5695d89aca8")
        out = sa.set_machine_guid(SYSTEM_REG, "11111111-2222-3333-4444-555555555555")
        self.assertEqual(sa.machine_guid(out), "11111111-2222-3333-4444-555555555555")
        self.assertEqual(sa.machine_guid(sa.set_machine_guid("", "11111111-2222-3333-4444-555555555555")),
                         "11111111-2222-3333-4444-555555555555")
        with self.assertRaises(ValueError):
            sa.set_machine_guid(SYSTEM_REG, "nope")

    def test_machine_guid_keeps_wrapped_neighbours(self):
        """B38: the other seeded registry value is one line; wrapped ones beside it stay."""
        beside = wrapped_token("Beside")
        reg = SYSTEM_REG.replace('"MachineGuid"', "\n".join(beside) + '\n"MachineGuid"')
        out = sa.set_machine_guid(reg, "11111111-2222-3333-4444-555555555555")
        self.assertEqual(sa.machine_guid(out), "11111111-2222-3333-4444-555555555555")
        self.assertEqual(sa.reg_values(sa.reg_section(out, sa.CRYPTOGRAPHY_KEY))[:len(beside)], beside)

    def test_values_are_kept_whole_and_unchanged(self):
        good = [*wrapped_token(), '"A"="with \\"quotes\\" and \\\\"', '@="x"', '"N"=dword:0000001f',
                '"E"=hex:', '"M"=hex(7):41,00', '"S"=str(2):"%PATH%"', '"Next"=hex:\\', "  01,02"]
        self.assertEqual(sa.reg_values(good), good)

    def test_only_values_pass(self):
        token = wrapped_token()
        for bad in (["[Software\\\\Wine]"],
                    ["#time=1"], [""], ["evil"], ["  01,02"],                 # nothing to continue
                    ['"A"="b"\n[Software\\\\Evil]\n"C"="d"'],                  # a header inside one line
                    ['"A"="b"\r[Evil]'], ['"A"="b\u2028[Evil]"'], ['"A"="b" [Evil]'],
                    ['"A"=hex:01,\\\n[Evil]\\'], ['"A"="open'], ['"A"=hex:zz'],
                    token[:-1],                                              # cut short
                    token[:2] + ["[Software\\\\Evil]"] + token[2:],            # broken by a header
                    token[:2] + ["  01,02\n[Evil]"]):
            with self.subTest(bad=bad):
                self.assertEqual(sa.reg_values(bad), [])
        self.assertEqual(sa.reg_values([*token[:3], '"B"="1"']), ['"B"="1"'])

    def test_registry_is_replaced_whole(self):
        """P2-19: a failed write leaves the old registry and its mode."""
        with tempfile.TemporaryDirectory() as td:
            reg = Path(td) / "user.reg"
            reg.write_text(USER_REG)
            reg.chmod(0o644)
            with mock.patch.object(sa.os, "fsync", side_effect=OSError("crash")), self.assertRaises(OSError):
                sa.replace_registry(reg, "half")
            self.assertEqual(reg.read_text(), USER_REG)
            self.assertEqual([p.name for p in Path(td).iterdir()], ["user.reg"])
            sa.replace_registry(reg, "WINE REGISTRY Version 2\n")
            self.assertEqual(reg.read_text(), "WINE REGISTRY Version 2\n")
            self.assertEqual(reg.stat().st_mode & 0o777, 0o644)


class CollectTest(unittest.TestCase):
    def test_collects_signed_in_accounts_and_runtimes(self):
        home = Path(tempfile.mkdtemp())
        signed_in_home(home)
        with mock.patch.object(sa, "keyring_lookup", side_effect=lambda n: f"secret-{n}"):
            got = sa.collect_accounts(sa.Roots.for_home(home))["accounts"]
        self.assertEqual(set(got), {"epic", "gog", "ubisoft", "xodus", "discord", sa.UBISOFT_RUNTIME,
                                    sa.BATTLENET_RUNTIME})
        self.assertIn("share:optima/auth.toml", got["ubisoft"]["files"])
        self.assertEqual(set(got["xodus"]["keyring"]), set(sa.XODUS_KEYRING_ITEMS))
        self.assertEqual(got[sa.UBISOFT_RUNTIME]["machineGuid"], "e253629b-5bfb-4c1c-a1f2-d5695d89aca8")
        self.assertEqual(got[sa.BATTLENET_RUNTIME]["unifiedAuth"], ['"WebToken"="secret-web-token"', '"Account"="12345"'])

    def test_xbox_only_as_the_full_keyring_set(self):
        home = Path(tempfile.mkdtemp())
        signed_in_home(home)
        partial = {"user-accounts-v2": "u", "nexus-subscription-v2": "n"}
        with mock.patch.object(sa, "keyring_lookup", side_effect=partial.get):
            got = sa.collect_accounts(sa.Roots.for_home(home), runtimes=False)["accounts"]
        self.assertNotIn("xodus", got)
        # B29: and the USB creator is told why, to say so before writing.
        with mock.patch.object(sa, "keyring_lookup", side_effect=partial.get):
            self.assertIn("xodus", sa.uncarried(sa.Roots.for_home(home)))
        full = dict.fromkeys(sa.XODUS_KEYRING_ITEMS, "v")
        with mock.patch.object(sa, "keyring_lookup", side_effect=full.get):
            self.assertEqual(sa.uncarried(sa.Roots.for_home(home)), {})
        self.assertEqual(sa.uncarried(sa.Roots.for_home(Path(tempfile.mkdtemp()))), {}, "not signed in: nothing to say")

    def test_include_limits_accounts(self):
        home = Path(tempfile.mkdtemp())
        signed_in_home(home)
        got = sa.collect_accounts(sa.Roots.for_home(home), include={"gog"}, keyring=False)["accounts"]
        self.assertEqual(set(got), {"gog"})


class UnlockTest(unittest.TestCase):
    def setUp(self):
        self.src = Path(tempfile.mkdtemp())
        signed_in_home(self.src)
        with mock.patch.object(sa, "keyring_lookup", side_effect=lambda n: f"secret-{n}"):
            payload = sa.collect_accounts(sa.Roots.for_home(self.src))
        payload["settings"] = {"metadata": {"igdbClientId": "id", "igdbClientSecret": "sec", "sgdbKey": "k"}}
        self.home = Path(tempfile.mkdtemp())
        self.ctx = make_ctx(self.home)
        self.bundle = self.home / ".config/mudos/seed/accounts.enc"
        sa.write_private(self.bundle, sa.encrypt_bundle(payload, "424242", n=FAST_N))
        patcher = mock.patch.object(seed, "ETC_ACCOUNTS", self.home / "etc-accounts.enc")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.stored = {}
        ks = mock.patch.object(sa, "keyring_store", side_effect=lambda n, v: self.stored.__setitem__(n, v) or True)
        ks.start()
        self.addCleanup(ks.stop)

    def run_(self, coro):
        return asyncio.run(coro)

    def test_status_lists_accounts_before_unlock(self):
        st = self.ctx.seed.rpc_status()
        self.assertTrue(st["pendingAccounts"])
        ids = [a["id"] for a in st["accounts"]]
        self.assertIn("epic", ids)
        self.assertIn("settings", ids)

    def test_unlock_writes_files_private_and_deletes_bundle(self):
        r = self.run_(self.ctx.seed.rpc_unlock_accounts("424242"))
        self.assertTrue(r["ok"], r)
        epic = self.home / ".config/mudos/providers/epic/user.json"
        self.assertEqual(epic.read_text(), '{"refresh_token": "epic"}')
        self.assertEqual(epic.stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.home / ".local/share/optima/auth.toml").read_text(), 'ticket = "x"\n')
        self.assertEqual((self.home / ".config/mudos/discord/token.json").read_text(), '{"d": 1}')
        self.assertEqual(set(self.stored), set(sa.XODUS_KEYRING_ITEMS))
        self.assertIn("settings:metadata", r["applied"])
        self.assertEqual(json.loads((self.home / ".config/mudos/metadata.json").read_text())["igdbClientId"], "id")
        self.assertFalse(self.bundle.exists())
        self.assertFalse(self.ctx.seed.rpc_status()["pendingAccounts"])
        self.assertIn("epic", self.ctx.refreshed)
        # No prefixes yet: both runtimes wait for them.
        self.assertEqual(sorted(r["runtimesPending"]), sorted(sa.RUNTIMES))

    def test_what_could_not_be_stored_is_kept_for_another_try(self):
        with mock.patch.object(sa, "keyring_store", return_value=False):       # locked
            r = self.run_(self.ctx.seed.rpc_unlock_accounts("424242"))
        self.assertFalse(r["ok"])
        self.assertIn(sa.NAMES["xodus"], r["message"])
        self.assertTrue(self.bundle.exists())
        epic = self.home / ".config/mudos/providers/epic/user.json"
        epic.write_text("signed in anew")
        self.assertEqual(self.run_(self.ctx.seed.rpc_unlock_accounts("000000"))["reason"], "pin")
        r = self.run_(self.ctx.seed.rpc_unlock_accounts("424242"))
        self.assertTrue(r["ok"], r)
        self.assertEqual((r["applied"], epic.read_text()), (["xodus"], "signed in anew"))
        self.assertEqual(set(self.stored), set(sa.XODUS_KEYRING_ITEMS))
        self.assertFalse(self.bundle.exists())

    def test_the_bundle_goes_only_once_its_accounts_are_on_the_disk(self):
        there = []
        with mock.patch.object(seed.os, "sync", side_effect=lambda: there.append(self.bundle.exists())):
            self.run_(self.ctx.seed.rpc_unlock_accounts("424242"))
        self.assertEqual(there, [True])

    def test_a_secret_is_private_from_its_first_moment(self):
        path, modes = self.home / "x/keys.json", []
        dump = json.dump

        def looked(data, stream, **kw):
            modes.append([p.stat().st_mode & 0o777 for p in path.parent.iterdir()])
            dump(data, stream, **kw)
        old = os.umask(0)
        try:
            with mock.patch.object(seed.json, "dump", looked):
                self.ctx.seed._write_secret_json(path, {"k": "v"})
        finally:
            os.umask(old)
        self.assertEqual((modes, path.stat().st_mode & 0o777), ([[0o600]], 0o600))
        self.assertEqual([p.name for p in path.parent.iterdir()], ["keys.json"])

    def test_a_network_name_keeps_its_spaces(self):
        self.assertEqual(seed.build_seed_payload(wifi_ssid=" Our Wi-Fi ")["wifi"]["ssid"], " Our Wi-Fi ")
        self.assertEqual(seed.build_seed_payload(wifi_ssid="  ")["wifi"]["ssid"], "")

    def test_social_networks_reload_their_sessions(self):
        reloaded = []
        net = SimpleNamespace(reload_session=lambda: reloaded.append("fluxer"))

        async def refresh():
            reloaded.append("refresh")
        self.ctx.social = SimpleNamespace(networks={"fluxer": net}, refresh=refresh)

        async def unlock():
            r = await self.ctx.seed.rpc_unlock_accounts("424242")
            await asyncio.sleep(0)
            return r
        self.assertTrue(self.run_(unlock())["ok"])
        self.assertEqual(reloaded, ["fluxer", "refresh"])

    def test_wrong_pin_is_rate_limited(self):
        for i in range(seed.UNLOCK_FREE_TRIES - 1):
            r = self.run_(self.ctx.seed.rpc_unlock_accounts("000000"))
            self.assertEqual((r["reason"], r["retryIn"]), ("pin", 0))
        r = self.run_(self.ctx.seed.rpc_unlock_accounts("000000"))
        self.assertEqual(r["retryIn"], seed.UNLOCK_BASE_DELAY)
        # Even the right PIN waits now.
        r = self.run_(self.ctx.seed.rpc_unlock_accounts("424242"))
        self.assertEqual(r["reason"], "wait")
        self.assertTrue(self.bundle.exists())
        self.assertGreater(self.ctx.seed.rpc_status()["retryIn"], 0)

    def test_files_outside_the_whitelist_are_never_written(self):
        payload = {"accounts": {"epic": {"files": {
            "home:.bashrc": base64.b64encode(b"evil").decode(),
            "config:providers/epic/user.json": base64.b64encode(b"{}").decode()}},
            "evil": {"files": {"home:.profile": base64.b64encode(b"x").decode()}}}}
        sa.write_private(self.bundle, sa.encrypt_bundle(payload, "424242", n=FAST_N))
        r = self.run_(self.ctx.seed.rpc_unlock_accounts("424242"))
        self.assertEqual(r["applied"], ["epic"])
        self.assertFalse((self.home / ".bashrc").exists())
        self.assertFalse((self.home / ".profile").exists())

    def test_discard(self):
        self.ctx.seed.rpc_discard_accounts()
        self.assertFalse(self.bundle.exists())

    def test_runtimes_applied_once_prefixes_exist(self):
        self.run_(self.ctx.seed.rpc_unlock_accounts("424242"))
        # Connect installed (its own MachineGuid) and Battle.net's prefix made.
        ubi = self.home / ".local/share/optima/connect-prefix"
        exe = ubi / "drive_c/Program Files (x86)/Ubisoft/Ubisoft Game Launcher/UbisoftConnect.exe"
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"MZ")
        (ubi / "system.reg").write_text(SYSTEM_REG.replace("e253629b-5bfb-4c1c-a1f2-d5695d89aca8",
                                                           "99999999-9999-9999-9999-999999999999"))
        bn = self.home / "Games/prefixes/battlenet-client"
        bn.mkdir(parents=True)
        (bn / "user.reg").write_text("WINE REGISTRY Version 2\n")
        with mock.patch.object(sa, "wineserver_running", return_value=False):
            done = self.ctx.seed.apply_pending_runtimes()
        self.assertEqual(sorted(done), sorted(sa.RUNTIMES))
        self.assertEqual(sa.machine_guid((ubi / "system.reg").read_text()), "e253629b-5bfb-4c1c-a1f2-d5695d89aca8")
        lg = ubi / "drive_c/users/steamuser/AppData/Local/Ubisoft Game Launcher"
        self.assertEqual((lg / "ConnectSecureStorage.dat").read_bytes(), b"\x01\x02storage")
        self.assertIn('"WebToken"="secret-web-token"', sa.reg_section((bn / "user.reg").read_text(), sa.UNIFIED_AUTH_KEY))
        self.assertTrue((bn / "drive_c/users/steamuser/AppData/Roaming/Battle.net/Battle.net.config").is_file())
        self.assertEqual(self.ctx.seed.rpc_status()["runtimesPending"], [])

    def _seed_battlenet(self, change=None):
        """Collect a wrapped token, carry it on a stick, unlock it and put it
        in: the console's registry before and after."""
        src = Path(tempfile.mkdtemp())
        signed_in_home(src)
        reg = src / "Games/prefixes/battlenet-client/user.reg"
        reg.write_text(USER_REG.replace('"WebToken"="secret-web-token"\n"Account"="12345"', "\n".join(wrapped_token())))
        payload = sa.collect_accounts(sa.Roots.for_home(src), include={sa.BATTLENET_RUNTIME}, keyring=False)
        if change:
            change(payload["accounts"][sa.BATTLENET_RUNTIME]["unifiedAuth"])
        sa.write_private(self.bundle, sa.encrypt_bundle(payload, "424242", n=FAST_N))
        self.assertTrue(self.run_(self.ctx.seed.rpc_unlock_accounts("424242"))["ok"])
        bn = self.home / "Games/prefixes/battlenet-client"
        bn.mkdir(parents=True)
        before = "WINE REGISTRY Version 2\n\n[Software\\\\Wine] 1\n\"Version\"=\"win10\"\n"
        (bn / "user.reg").write_text(before)
        with mock.patch.object(sa, "wineserver_running", return_value=False):
            self.assertEqual(self.ctx.seed.apply_pending_runtimes(), [sa.BATTLENET_RUNTIME])
        return reg.read_bytes(), before, (bn / "user.reg").read_bytes()

    def test_wrapped_token_arrives_byte_for_byte(self):
        """B38: only its first line did, and Battle.net then dropped the sign-in."""
        source, _, got = self._seed_battlenet()
        token = "\n".join(wrapped_token()).encode()
        self.assertGreater(token.count(b"\n"), 3)
        self.assertIn(b"\n" + token + b"\n", source)
        header = b"[Software\\\\Blizzard Entertainment\\\\Battle.net\\\\UnifiedAuth]"
        section = got.split(header, 1)[1].split(b"\n", 1)[1]
        self.assertEqual(section, token + b"\n\n")
        digits = section.split(b"hex:", 1)[1].replace(b"\\\n", b"").replace(b" ", b"").strip()
        self.assertEqual(bytes.fromhex(digits.replace(b",", b"").decode()), TOKEN)

    def test_damaged_token_writes_nothing_else(self):
        _, before, got = self._seed_battlenet(
            lambda lines: lines.insert(2, "[Software\\\\Wine]\n\"Version\"=\"evil\""))
        self.assertEqual(got.decode(), before)

    def test_runtime_waits_for_wineserver(self):
        self.run_(self.ctx.seed.rpc_unlock_accounts("424242"))
        bn = self.home / "Games/prefixes/battlenet-client"
        bn.mkdir(parents=True)
        (bn / "user.reg").write_text("WINE REGISTRY Version 2\n")
        with mock.patch.object(sa, "wineserver_running", return_value=True):
            self.assertEqual(self.ctx.seed.apply_pending_runtimes(), [])
        self.assertIn(sa.BATTLENET_RUNTIME, self.ctx.seed.rpc_status()["runtimesPending"])


CONNECT_SESSION = {"ConnectSecureStorage.dat": b"\x01\x02storage", "settings.yaml": b"a: 1\n",
                   "user.vdat": b"names key-a", "store/0a1b.bin": b"key-a", "store/2c3d.bin": b"key-b"}


class UbisoftSessionTest(unittest.TestCase):
    """Connect's login, user.vdat and store/ keys travel as one session."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.source, self.target = Path(tmp.name) / "a", Path(tmp.name) / "b"
        signed_in_home(self.source)
        self.prefix = self.target / ".local/share/optima/connect-prefix"
        exe = self.prefix / "drive_c/Program Files (x86)/Ubisoft/Ubisoft Game Launcher/UbisoftConnect.exe"
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"MZ")
        self.other = SYSTEM_REG.replace("e253629b", "99999999")
        (self.prefix / "system.reg").write_text(self.other)
        self.folder = self.folder_in(self.prefix)
        pt = mock.patch.object(sa, "wineserver_running", return_value=False)
        pt.start()
        self.addCleanup(pt.stop)

    @staticmethod
    def folder_in(prefix: Path) -> Path:
        return prefix / "drive_c/users/steamuser/AppData/Local/Ubisoft Game Launcher"

    def collect(self):
        return sa.collect_accounts(sa.Roots.for_home(self.source), include={sa.UBISOFT_RUNTIME},
                                   keyring=False)["accounts"].get(sa.UBISOFT_RUNTIME)

    def old_session(self):
        (self.folder / "store").mkdir(parents=True)
        for name, data in {"ConnectSecureStorage.dat": b"old", "user.vdat": b"old vdat", "store/old.bin": b"old key",
                           "store/0a1b.bin": b"old key-a", "other.txt": b"mine"}.items():
            (self.folder / name).write_bytes(data)

    def there(self) -> dict[str, bytes]:
        return {str(p.relative_to(self.folder)): p.read_bytes() for p in self.folder.rglob("*") if p.is_file()}

    def test_the_whole_session_is_carried(self):
        self.assertTrue(sa.apply_ubisoft_runtime(self.prefix, json.loads(json.dumps(self.collect()))))
        self.assertEqual(self.there(), CONNECT_SESSION)
        self.assertTrue(all(p.stat().st_mode & 0o777 == 0o600 for p in self.folder.rglob("*") if p.is_file()))

    def test_nothing_of_an_earlier_session_is_left(self):
        self.old_session()
        self.assertTrue(sa.apply_ubisoft_runtime(self.prefix, self.collect()))
        self.assertEqual(self.there(), {**CONNECT_SESSION, "other.txt": b"mine"})

    def test_a_seed_without_user_vdat_or_keys_leaves_no_old_ones(self):
        """An older Connect's session, or a stick written before store/ was carried."""
        for path in (self.folder_in(self.source / ".local/share/optima/connect-prefix")).glob("store/*"):
            path.unlink()
        (self.folder_in(self.source / ".local/share/optima/connect-prefix") / "user.vdat").unlink()
        self.old_session()
        self.assertTrue(sa.apply_ubisoft_runtime(self.prefix, self.collect()))
        self.assertEqual(set(self.there()), {"ConnectSecureStorage.dat", "settings.yaml", "other.txt"})

    def test_the_login_is_written_last(self):
        written = []
        real = sa.write_private
        with mock.patch.object(sa, "write_private", side_effect=lambda p, d: (written.append(p.name), real(p, d))):
            sa.apply_ubisoft_runtime(self.prefix, self.collect())
        self.assertEqual(written[-1], "ConnectSecureStorage.dat")

    def test_a_damaged_or_empty_seed_leaves_the_session_alone(self):
        self.old_session()
        before = self.there()
        entry = self.collect()
        entry["files"]["store/0a1b.bin"] = "not base64!"
        with self.assertRaises(ValueError):
            sa.apply_ubisoft_runtime(self.prefix, entry)
        self.assertTrue(sa.apply_ubisoft_runtime(self.prefix, {"files": {}, "machineGuid": "x"}))
        self.assertEqual(self.there(), before)
        self.assertEqual((self.prefix / "system.reg").read_text(), self.other)

    def test_a_running_connect_keeps_its_session(self):
        self.old_session()
        before = self.there()
        with mock.patch.object(sa, "wineserver_running", return_value=True):
            self.assertFalse(sa.apply_ubisoft_runtime(self.prefix, self.collect()))
        self.assertEqual(self.there(), before)

    def test_a_bundle_writes_only_connects_own_files(self):
        entry = self.collect()
        for name in ("store/../../x.bin", "../x.bin", "store/a/b.bin", "/tmp/x.bin", "store/x.exe", "store/x.bin\n"):
            entry["files"][name] = "eA=="
        sa.apply_ubisoft_runtime(self.prefix, entry)
        self.assertEqual(self.there(), CONNECT_SESSION)

    def test_an_unreadable_part_carries_nothing(self):
        real = Path.read_bytes

        def read(path):
            if path.name == "0a1b.bin":
                raise PermissionError(path)
            return real(path)
        roots = sa.Roots.for_home(self.source)
        with mock.patch.object(sa, "keyring_lookup", return_value="v"):
            self.assertEqual(sa.uncarried(roots), {})
            with mock.patch.object(Path, "read_bytes", read):
                self.assertIsNone(self.collect())
                # And the USB creator says so.
                self.assertEqual(set(sa.uncarried(roots)), {sa.UBISOFT_RUNTIME})


class SplitSeedTest(unittest.TestCase):
    def test_secrets_leave_the_plain_seed(self):
        payload = seed.build_seed_payload(wifi_ssid="home", wifi_psk="pw", romm_url="http://r", romm_token="t",
                                          igdb_client_id="i", timezone="Europe/London")
        plain, secret = seed.split_seed(payload)
        self.assertEqual(plain["wifi"]["ssid"], "home")
        self.assertEqual(plain["timezone"], "Europe/London")
        for k in seed.SECRET_SECTIONS:
            self.assertNotIn(k, plain)
        self.assertEqual(secret["romm"]["token"], "t")


if __name__ == "__main__":
    unittest.main()


class PlainSeedHasNoSecrets(unittest.TestCase):
    """P1-2: without an accounts PIN the stick carries no key, token,
    password or SSH private key; where the servers are still travels."""

    def test_strip_secrets(self):
        from mudosd.seed import build_seed_payload, strip_secrets
        full = build_seed_payload(
            igdb_client_id="cid", igdb_client_secret="csecret", sgdb_key="sgdb",
            romm_url="https://romm.lan/", romm_token="rtok", romm_username="ann", romm_password="rpw",
            ra_username="ann", ra_api_key="rakey", ra_token="ratok",
            homesaves_host="nas.lan", homesaves_port=2222, homesaves_user="ann",
            homesaves_path="/saves", homesaves_password="hspw",
            homesaves_key={"key": "-----BEGIN OPENSSH PRIVATE KEY-----x", "publicKey": "ssh-ed25519 AAA"},
            wifi_ssid="Home", wifi_psk="wifipass", timezone="Europe/London")
        plain = strip_secrets(full)
        text = json.dumps(plain)
        for secret in ("csecret", "sgdb", "rtok", "rpw", "rakey", "ratok", "hspw",
                       "PRIVATE KEY", "consoleKey", '"cid"'):
            self.assertNotIn(secret, text)
        self.assertNotIn("metadata", plain)
        self.assertEqual(plain["romm"], {"url": "https://romm.lan", "username": "ann"})
        self.assertEqual(plain["retroachievements"], {"username": "ann"})
        self.assertEqual(plain["homesaves"], {"host": "nas.lan", "port": 2222, "user": "ann", "path": "/saves"})
        self.assertEqual(plain["wifi"]["psk"], "wifipass")      # the installer needs it unattended
        self.assertEqual(plain["timezone"], "Europe/London")
        self.assertIn("password", full["romm"])                 # the input is not changed

    def test_view_strips_when_nothing_is_encrypted(self):
        src = (Path(__file__).resolve().parents[2]
               / "desktop/mudos_desktop/usb_creator/view.py").read_text()
        self.assertIn("seed_out, cleaned = without_address_sign_ins(strip_secrets(seed_payload))", src)
        self.assertIn('if accounts_on and seed_payload.get("homesaves", {}).get("host")', src)
