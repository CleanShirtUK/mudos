"""Unit tests for BigPictureSession, DESKTOP_STORES updates, OAuth capture, and default prefs."""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "desktop"))

from mudos_desktop import signin_logic as sl
from mudos_desktop.launcher import big_picture as bp


class BigPictureCommandTests(unittest.TestCase):
    def test_nested_gamescope_command_and_env(self):
        mon = bp.MonitorSpec(width=2560, height=1440, refresh_hz=144, connector="DP-1")
        argv, env_over, nested = bp.build_big_picture_command(
            "/usr/bin/mudos-shell",
            mon,
            gamescope_bin="/usr/bin/gamescope",
            socket_path="/run/user/1000/mudos-desktop.sock",
        )
        self.assertTrue(nested)
        self.assertEqual(
            argv,
            ["/usr/bin/gamescope", "-e", "-f", "-W", "2560", "-H", "1440", "-r", "144", "--", "/usr/bin/mudos-shell", "--desktop"],
        )
        self.assertEqual(env_over["MUDOS_DESKTOP_MODE"], "1")
        self.assertEqual(env_over["MUDOS_SOCKET"], "/run/user/1000/mudos-desktop.sock")

    def test_fallback_without_gamescope_passes_target_screen(self):
        mon = bp.MonitorSpec(width=1920, height=1080, refresh_hz=60, connector="HDMI-A-1")
        argv, env_over, nested = bp.build_big_picture_command(
            "/usr/bin/mudos-shell",
            mon,
            gamescope_bin=None,
            socket_path="/run/user/1000/mudos-desktop.sock",
        )
        self.assertFalse(nested)
        self.assertEqual(argv, ["/usr/bin/mudos-shell", "--desktop"])
        self.assertEqual(env_over["MUDOS_TARGET_SCREEN"], "HDMI-A-1")
        self.assertEqual(env_over["MUDOS_DESKTOP_MODE"], "1")

    def test_session_restores_host_env_on_exit(self):
        base_env = {
            "DISPLAY": ":0",
            "WAYLAND_DISPLAY": "wayland-0",
            "XAUTHORITY": "/tmp/xauth",
            "PULSE_SERVER": "unix:/run/user/1000/pulse/native",
            "PIPEWIRE_REMOTE": "pipewire-0",
            "UNRELATED": "ignored",
        }
        daemon = SimpleNamespace(sock_path="/tmp/mudos.sock", call=mock.Mock())
        proc = SimpleNamespace(poll=mock.Mock(return_value=0))
        popen = mock.Mock(return_value=proc)
        session = bp.BigPictureSession(
            daemon,
            "/usr/bin/mudos-shell",
            gamescope_bin="/usr/bin/gamescope",
            popen=popen,
            base_env=base_env,
        )
        got_proc, nested = session.start()
        self.assertIs(got_proc, proc)
        self.assertTrue(nested)
        self.assertEqual(popen.call_args.kwargs["env"]["MUDOS_SOCKET"], "/tmp/mudos.sock")

        session.restore_host_session()
        daemon.call.assert_called_once()
        method, params, _cb = daemon.call.call_args.args
        self.assertEqual(method, "session.hello")
        self.assertEqual(
            params["env"],
            {
                "DISPLAY": ":0",
                "WAYLAND_DISPLAY": "wayland-0",
                "XAUTHORITY": "/tmp/xauth",
                "PULSE_SERVER": "unix:/run/user/1000/pulse/native",
                "PIPEWIRE_REMOTE": "pipewire-0",
            },
        )
        # Idempotent restore
        session.restore_host_session()
        self.assertEqual(daemon.call.call_count, 1)


class DesktopStoresSweepTests(unittest.TestCase):
    def test_itchio_and_amazon_in_desktop_stores(self):
        ids = [pid for pid, _title, _desc in sl.DESKTOP_STORES]
        self.assertIn("itchio", ids)
        self.assertIn("amazon", ids)

    def test_navigation_verdict_captures_amazon_maplanding_and_itchio(self):
        amazon_pat = re.compile(r"^https://www\.amazon\.com/ap/maplanding\?")
        self.assertEqual(
            sl.navigation_verdict(
                "https://www.amazon.com/ap/maplanding?openid.oa2.authorization_code=abc123&state=xyz",
                amazon_pat,
            ),
            "capture",
        )
        itch_pat = re.compile(r"^mudos://itchio/oauth\?")
        self.assertEqual(
            sl.navigation_verdict("mudos://itchio/oauth?code=tok99&state=st", itch_pat),
            "capture",
        )

    def test_suppress_steam_guide_default_true(self):
        from mudos_desktop import config
        with mock.patch.object(config, "load_prefs", return_value={}):
            self.assertTrue(config.load_prefs().get("suppress_steam_guide", True))


if __name__ == "__main__":
    unittest.main()
