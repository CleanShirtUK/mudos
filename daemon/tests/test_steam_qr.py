"""Valve's Steam client signed in by the console's own QR code (steam_qr)."""

import asyncio
import base64
import json
import os
import stat
import tempfile
import unittest
import zlib
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from mudosd import steam_qr
from mudosd.steam_qr import pb_bytes, pb_decode, pb_fixed64, pb_varint


def _jwt(sub="76561198000000001"):
    def part(obj):
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).rstrip(b"=").decode()
    return f'{part({"typ": "JWT", "alg": "EdDSA"})}.{part({"sub": sub, "aud": ["client", "web"], "per": 1})}.c2ln'


class ProtobufTest(unittest.TestCase):
    def test_varints_round_trip_including_negative_int32(self):
        for value in (0, 1, 127, 128, 300, 2**32, 2**63):
            self.assertEqual(pb_decode(pb_varint(1, value))[1], [value])
        # int32 -203: ten bytes, two's complement on 64 bits.
        encoded = pb_varint(3, -203)
        self.assertEqual(len(encoded), 11)
        self.assertEqual(pb_decode(encoded)[3][0] - (1 << 64), -203)

    def test_begin_request_names_a_steam_client_on_linux(self):
        fields = pb_decode(steam_qr.begin_request("Mudos Console"))
        self.assertEqual(fields[1], [b"Mudos Console"])
        self.assertEqual(fields[2], [steam_qr.PLATFORM_STEAM_CLIENT])
        self.assertEqual(fields[4], [b"Client"])
        details = pb_decode(fields[3][0])
        self.assertEqual(details[1], [b"Mudos Console"])
        self.assertEqual(details[2], [1])
        self.assertEqual(details[3][0] - (1 << 64), steam_qr.OS_LINUX_UNKNOWN)

    def test_parse_begin_and_poll(self):
        import struct
        body = (pb_varint(1, 42) + pb_bytes(2, "https://s.team/q/1/42") + pb_bytes(3, b"\x01" * 16)
                + b"\x25" + struct.pack("<f", 5.0) + pb_varint(6, 1))
        session = steam_qr.parse_begin(body)
        self.assertEqual((session.client_id, session.url, session.interval), (42, "https://s.team/q/1/42", 5.0))
        self.assertEqual(session.request_id, b"\x01" * 16)
        poll = steam_qr.parse_poll(pb_varint(1, 43) + pb_bytes(2, "https://s.team/q/1/43") + pb_varint(5, 1))
        self.assertEqual(poll["new_client_id"], 43)
        self.assertTrue(poll["scanned"])
        self.assertEqual(poll["refresh_token"], "")
        self.assertEqual(pb_decode(steam_qr.poll_request(43, b"r"))[2], [b"r"])

    def test_empty_begin_is_refused(self):
        with self.assertRaises(steam_qr.SteamAuthError):
            steam_qr.parse_begin(b"")

    def test_truncated_and_odd_wire_types(self):
        with self.assertRaises(ValueError):
            pb_decode(b"\x0a\x05ab")
        self.assertEqual(pb_decode(pb_fixed64(3, 7))[3], [7])

    def test_steam_id_from_token(self):
        self.assertEqual(steam_qr.steam_id_of(_jwt()), "76561198000000001")
        with self.assertRaises(steam_qr.SteamAuthError):
            steam_qr.steam_id_of("not.a.jwt")


class PollTest(unittest.TestCase):
    def test_rotation_then_approval(self):
        session = steam_qr.QrSession(1, b"r", "https://s.team/q/1/1")
        answers = [pb_varint(1, 2) + pb_bytes(2, "https://s.team/q/1/2"),
                   pb_bytes(3, _jwt()) + pb_bytes(6, "player")]
        with mock.patch.object(steam_qr, "call", side_effect=answers) as call:
            self.assertIsNone(steam_qr.poll(session))
            self.assertEqual((session.client_id, session.url), (2, "https://s.team/q/1/2"))
            approved = steam_qr.poll(session)
        self.assertEqual(call.call_args_list[1].args[0], "PollAuthSessionStatus")
        self.assertEqual(pb_decode(call.call_args_list[1].args[1])[1], [2])   # the rotated client id
        self.assertEqual((approved.account_name, approved.steam_id), ("player", "76561198000000001"))
        self.assertNotIn(approved.refresh_token, repr(approved))   # never in logs

    def test_token_without_account_name_is_refused(self):
        session = steam_qr.QrSession(1, b"r", "u")
        with mock.patch.object(steam_qr, "call", return_value=pb_bytes(3, _jwt())), \
             self.assertRaises(steam_qr.SteamAuthError):
            steam_qr.poll(session)


class ConnectCacheTest(unittest.TestCase):
    def test_key_is_crc32_of_the_lower_case_name_and_a_one(self):
        self.assertEqual(steam_qr.connect_cache_key("Player"),
                         format(zlib.crc32(b"player"), "x") + "1")

    def test_round_trip_in_valves_layout(self):
        token = _jwt() + "x" * 400
        blob = steam_qr.encrypt_token("player", token, iv=b"\0" * 16)
        data = bytes.fromhex(blob)
        # 16 bytes of encrypted IV, then whole CBC blocks (PKCS#7).
        self.assertEqual(len(data), 16 + (len(token) // 16 + 1) * 16)
        self.assertEqual(steam_qr.decrypt_token("player", blob), token)
        self.assertNotEqual(steam_qr.encrypt_token("player", token), steam_qr.encrypt_token("player", token))
        with self.assertRaises(ValueError):
            steam_qr.decrypt_token("someone-else", blob)

    def test_matches_an_independent_implementation(self):
        """Valve's SymmetricEncrypt, written out from first principles."""
        import hashlib

        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        key = hashlib.sha256(b"player").digest()
        iv = bytes(range(16))
        token = b"abc.def.ghi"
        padded = token + bytes([16 - len(token) % 16]) * (16 - len(token) % 16)
        ecb = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
        cbc = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
        expected = (ecb.update(iv) + ecb.finalize() + cbc.update(padded) + cbc.finalize()).hex()
        self.assertEqual(steam_qr.encrypt_token("player", token.decode(), iv=iv), expected)


LOCAL = '''"MachineUserConfigStore"
{
\t"Software"
\t{
\t\t"Valve"
\t\t{
\t\t\t"Steam"
\t\t\t{
\t\t\t\t"ConnectCache"
\t\t\t\t{
\t\t\t\t\t"deadbeef1"\t\t"00"
\t\t\t\t}
\t\t\t\t"Other"\t\t"kept"
\t\t\t}
\t\t}
\t}
}
'''
REGISTRY = '''"Registry"
{
\t"HKCU"
\t{
\t\t"Software"
\t\t{
\t\t\t"Valve"
\t\t\t{
\t\t\t\t"Steam"
\t\t\t\t{
\t\t\t\t\t"language"\t\t"english"
\t\t\t\t\t"AutoLoginUser"\t\t"someone"
\t\t\t\t}
\t\t\t}
\t\t}
\t}
}
'''


class WriteLoginTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.registry = self.root / "registry.vdf"
        self.approved = steam_qr.Approved("player", _jwt(), "76561198000000001")

    def _mode(self, path):
        return stat.S_IMODE(os.stat(path).st_mode)

    def test_fresh_client_folder(self):
        steam_qr.write_client_login(self.root, self.approved, self.registry, now=1700000000)
        users = steam_qr.vdf_parse((self.root / "config/loginusers.vdf").read_text())["users"]
        self.assertEqual(users["76561198000000001"]["AccountName"], "player")
        self.assertEqual(users["76561198000000001"]["AllowAutoLogin"], "1")
        self.assertEqual(users["76561198000000001"]["RememberPassword"], "1")
        self.assertEqual(users["76561198000000001"]["Timestamp"], "1700000000")
        local = steam_qr.vdf_parse((self.root / "local.vdf").read_text())
        cache = local["MachineUserConfigStore"]["Software"]["Valve"]["Steam"]["ConnectCache"]
        self.assertEqual(list(cache), [steam_qr.connect_cache_key("player")])
        self.assertEqual(steam_qr.decrypt_token("player", cache[steam_qr.connect_cache_key("player")]), self.approved.refresh_token)
        reg = steam_qr.vdf_parse(self.registry.read_text())
        self.assertEqual(reg["Registry"]["HKCU"]["Software"]["Valve"]["Steam"]["AutoLoginUser"], "player")
        for path in (self.root / "config/loginusers.vdf", self.root / "local.vdf", self.registry):
            self.assertEqual(self._mode(path), 0o600)
        self.assertEqual(steam_qr.client_login_account(self.root), "player")
        # Without the account's SteamID in config.vdf, a fresh client logs on
        # as [U:1:0] and Steam refuses the token ("Invalid Password").
        config = steam_qr.vdf_parse((self.root / "config/config.vdf").read_text())
        accounts = config["InstallConfigStore"]["Software"]["Valve"]["Steam"]["Accounts"]
        self.assertEqual(accounts, {"player": {"SteamID": "76561198000000001"}})
        self.assertEqual([p.name for p in self.root.rglob(".*mudos-*")], [])   # no temp files left

    def test_config_vdf_keeps_the_clients_settings(self):
        (self.root / "config").mkdir()
        (self.root / "config/config.vdf").write_text(
            '"InstallConfigStore"\n{\n\t"Software"\n\t{\n\t\t"Valve"\n\t\t{\n\t\t\t"Steam"\n\t\t\t{\n'
            '\t\t\t\t"SteamController_XBoxSupport"\t\t"0"\n\t\t\t\t"Accounts"\n\t\t\t\t{\n'
            '\t\t\t\t\t"Player"\n\t\t\t\t\t{\n\t\t\t\t\t\t"SteamID"\t\t"1"\n\t\t\t\t\t}\n'
            '\t\t\t\t}\n\t\t\t}\n\t\t}\n\t}\n}\n')
        steam_qr.write_client_login(self.root, self.approved)
        steam = steam_qr.vdf_parse((self.root / "config/config.vdf").read_text())["InstallConfigStore"]["Software"]["Valve"]["Steam"]
        self.assertEqual(steam["SteamController_XBoxSupport"], "0")
        self.assertEqual(steam["Accounts"], {"player": {"SteamID": "76561198000000001"}})

    def test_replaces_another_accounts_token_and_keeps_the_rest(self):
        (self.root / "local.vdf").write_text(LOCAL)
        self.registry.write_text(REGISTRY)
        steam_qr.write_client_login(self.root, self.approved, self.registry)
        steam = steam_qr.vdf_parse((self.root / "local.vdf").read_text())["MachineUserConfigStore"]["Software"]["Valve"]["Steam"]
        self.assertEqual(steam["Other"], "kept")
        self.assertNotIn("deadbeef1", steam["ConnectCache"])
        reg = steam_qr.vdf_parse(self.registry.read_text())["Registry"]["HKCU"]["Software"]["Valve"]["Steam"]
        self.assertEqual((reg["language"], reg["AutoLoginUser"]), ("english", "player"))

    def test_the_provider_sees_the_client_signed_in(self):
        from mudosd.providers.steam import SteamProvider
        p = SteamProvider.__new__(SteamProvider)
        p.ctx = SimpleNamespace(paths=SimpleNamespace(home=self.root))
        steam_root = self.root / ".local/share/Steam"
        self.assertFalse(p._client_signed_in())
        steam_qr.write_client_login(steam_root, self.approved)
        self.assertTrue(p._client_signed_in())

    def test_no_account_when_the_token_does_not_decrypt(self):
        steam_qr.write_client_login(self.root, self.approved)
        text = (self.root / "local.vdf").read_text()
        key = steam_qr.connect_cache_key("player")
        (self.root / "local.vdf").write_text(text.replace(key, "00000001"))
        self.assertEqual(steam_qr.client_login_account(self.root), "")


class ProviderQrTest(unittest.IsolatedAsyncioTestCase):
    def _provider(self):
        from mudosd.providers import steam
        p = steam.SteamProvider.__new__(steam.SteamProvider)
        p.notes = []
        p.ctx = SimpleNamespace(rpc=SimpleNamespace(notify=lambda m, params: p.notes.append((m, params))),
                                paths=SimpleNamespace(home=Path(tempfile.mkdtemp())),
                                library=SimpleNamespace(push_provider=mock.AsyncMock()))
        p.rejected = lambda: None
        return steam, p

    async def test_start_shows_the_code_at_once_and_approval_writes_the_login(self):
        steam, p = self._provider()
        session = steam_qr.QrSession(1, b"r", "https://s.team/q/1/1", interval=0.01)
        approved = steam_qr.Approved("player", _jwt(), "76561198000000001")
        polls = iter([None, approved])

        def poll(s):
            result = next(polls)
            if result is None:
                s.url = "https://s.team/q/1/2"   # rotated
            return result
        p._bootstrap_client = mock.AsyncMock()
        with mock.patch.object(steam.shutil, "which", return_value="/usr/bin/steam"), \
             mock.patch.object(steam_qr, "begin", return_value=session), \
             mock.patch.object(steam_qr, "poll", side_effect=poll), \
             mock.patch.object(steam, "_steam_running", return_value=False):
            sign_in = await p.client_qr_start()
            self.assertEqual((sign_in.method, sign_in.url), ("qr", "https://s.team/q/1/1"))
            await asyncio.wait_for(p._client_qr_task, 2)
            await asyncio.sleep(0)
        self.assertIn(("signin.update", {"provider": "steam", "part": "client", "url": "https://s.team/q/1/2"}), p.notes)
        self.assertIn(("signin.client", {"provider": "steam", "account": "player"}), p.notes)
        root = p.ctx.paths.home / ".local/share/Steam"
        self.assertEqual(steam_qr.client_login_account(root), "player")
        reg = steam_qr.vdf_parse((p.ctx.paths.home / ".steam/registry.vdf").read_text())
        self.assertEqual(reg["Registry"]["HKCU"]["Software"]["Valve"]["Steam"]["AutoLoginUser"], "player")
        p._bootstrap_client.assert_awaited()

    async def test_expired_session_gets_a_new_code(self):
        _steam, p = self._provider()
        first = steam_qr.QrSession(1, b"r", "https://s.team/q/1/1", interval=0.01)
        second = steam_qr.QrSession(2, b"s", "https://s.team/q/1/9", interval=0.01)
        calls = iter([steam_qr.SteamAuthError("expired", 27), asyncio.CancelledError()])

        def poll(s):
            raise next(calls)
        with mock.patch.object(steam_qr, "begin", return_value=second), \
             mock.patch.object(steam_qr, "poll", side_effect=poll), \
             self.assertRaises(asyncio.CancelledError):
            await p._poll_client_qr(first)
        self.assertIn(("signin.update", {"provider": "steam", "part": "client", "url": "https://s.team/q/1/9"}), p.notes)

    async def test_refusal_is_reported_once(self):
        _steam, p = self._provider()
        session = steam_qr.QrSession(1, b"r", "u", interval=0.01)
        with mock.patch.object(steam_qr, "poll", side_effect=steam_qr.SteamAuthError("denied", 15)):
            await p._poll_client_qr(session)
        self.assertEqual([m for m, _ in p.notes], ["signin.failed"])
        self.assertEqual(p.notes[0][1]["part"], "client")

    async def test_cancel_stops_polling(self):
        steam, p = self._provider()
        session = steam_qr.QrSession(1, b"r", "u", interval=10)
        with mock.patch.object(steam.shutil, "which", return_value="/usr/bin/steam"), \
             mock.patch.object(steam_qr, "begin", return_value=session):
            await p.client_qr_start()
            task = p._client_qr_task
            await p.client_qr_cancel()
        self.assertTrue(task.cancelled())
        self.assertIsNone(p._client_qr_task)

    async def test_bootstrap_closes_a_client_that_refused_the_sign_in(self):
        steam, p = self._provider()
        p.warm_client = mock.AsyncMock()
        p.client_close = mock.AsyncMock()
        p._client_logged_on = lambda: False
        p._client_signed_in = lambda: False    # it cleared the token
        with mock.patch.object(steam.asyncio, "sleep", mock.AsyncMock()), \
             mock.patch.object(steam, "_steam_running", return_value=True):
            await p._bootstrap_client()
        p.client_close.assert_awaited_once()
        self.assertEqual([m for m, _ in p.notes], ["notice"])
        p.ctx.library.push_provider.assert_awaited()

    async def test_bootstrap_waits_for_the_logon(self):
        steam, p = self._provider()
        p.warm_client = mock.AsyncMock()
        p.client_close = mock.AsyncMock()
        states = iter([False, False, True])
        p._client_logged_on = lambda: next(states)
        p._client_signed_in = lambda: True
        with mock.patch.object(steam.asyncio, "sleep", mock.AsyncMock()), \
             mock.patch.object(steam, "_steam_running", return_value=True):
            await p._bootstrap_client()
        p.client_close.assert_not_awaited()
        self.assertEqual(p.notes, [])
        self.assertIsNone(p._bootstrap_task)

    async def test_running_client_is_closed_before_writing(self):
        steam, p = self._provider()
        order = []
        p.client_close = mock.AsyncMock(side_effect=lambda: order.append("close"))
        p._stop_wedged_client = mock.AsyncMock()
        p._bootstrap_client = mock.AsyncMock()
        running = iter([True, False])
        real = steam_qr.write_client_login
        with mock.patch.object(steam, "_steam_running", side_effect=lambda: next(running)), \
             mock.patch.object(steam_qr, "write_client_login",
                               side_effect=lambda *a: (order.append("write"), real(*a))):
            await p._client_approved(steam_qr.Approved("player", _jwt(), "76561198000000001"))
            await asyncio.sleep(0)
        self.assertEqual(order, ["close", "write"])
        p._stop_wedged_client.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
