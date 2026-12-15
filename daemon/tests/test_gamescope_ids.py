"""The daemon's gamescope app ids match the shell's (shell/src/gamescope.cpp)."""
import unittest

from mudosd.gamescope import HOME_APP_ID, STEAM_CLIENT_APP_ID, app_id_for


class AppIdTest(unittest.TestCase):
    def test_matches_the_shell(self):
        # Read from the console: GAMESCOPECTRL_BASELAYER_APPID while the shell
        # ran romm:3582.
        self.assertEqual(app_id_for("romm:3582"), 2054164836)

    def test_steam_client(self):
        self.assertEqual(app_id_for("system:steam-client"), STEAM_CLIENT_APP_ID)

    def test_never_zero_or_home(self):
        for gid in ("", "steam:1", "kyty_ps5:PPSA38500", "romm:ü€𝄞"):
            self.assertNotIn(app_id_for(gid), (0, HOME_APP_ID))
            self.assertLess(app_id_for(gid), 2**31 + 1000)


if __name__ == "__main__":
    unittest.main()
