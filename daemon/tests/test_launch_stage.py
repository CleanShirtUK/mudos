import unittest

from mudosd.launcher import _client_sign_in_stage, _installing_stage, _stage_for

STEAM_CLIENT = [
    "/home/mudos/.local/share/steam/steamrt64/steam -srt-logger-opened -silent",
    "/usr/lib/pressure-vessel/from-host/libexec/steam-runtime-tools-0/pv-adverb --prefix=/usr/lib/pressure-vessel",
    "/home/mudos/.local/share/steam/steamapps/common/steamlinuxruntime_4/pressure-vessel/libexec/steam-runtime-tools-0/srt-bwrap --args 39",
]
PROTON = "/home/mudos/.local/share/steam/compatibilitytools.d/ge-proton11-16-x86_64/proton"


class LaunchStageTest(unittest.TestCase):
    """P2-2: the splash names what the game itself is doing."""

    def test_flatpak_or_retroarch_ignore_the_background_steam_client(self):
        game = ["/usr/bin/flatpak run org.supertuxproject.supertux2", "bwrap --args 40 supertux2"]
        self.assertEqual(_stage_for(game, STEAM_CLIENT, "SuperTux", None, False), ("", ""))
        self.assertEqual(_stage_for(["retroarch -l /usr/lib/libretro/snes9x_libretro.so rom.sfc"],
                                    STEAM_CLIENT, "Zelda", None, False), ("", ""))

    def test_gog_running_game_is_not_downloading_ge_proton(self):
        game = [f"python3 /usr/bin/umu-run /games/gog/witcher/witcher.exe",
                f"python3 {PROTON} waitforexitandrun /games/gog/witcher/witcher.exe",
                "c:\\windows\\system32\\services.exe",
                "z:\\games\\gog\\witcher\\witcher.exe"]
        self.assertEqual(_stage_for(game, [], "The Witcher", None, False), ("Launching The Witcher…", ""))

    def test_real_ge_proton_download(self):
        game = ["python3 /usr/bin/umu-run game.exe",
                "curl -l -o /home/mudos/.cache/umu/ge-proton11-16.tar.gz https://github.com/..."]
        self.assertEqual(_stage_for(game, [], "X", None, False)[0], "Downloading GE-Proton runtime…")

    def test_umu_before_the_game_starts(self):
        self.assertEqual(_stage_for(["python3 /usr/bin/umu-run game.exe"], [], "X", None, False)[0],
                         "Preparing Proton runtime…")

    def test_steam_runtime_only_inside_the_game(self):
        game = ["/usr/bin/aurelia play 26800 --steam",
                "/home/mudos/.local/share/steam/steamapps/common/steamlinuxruntime_4/pressure-vessel/bin/pressure-vessel-wrap --verb=waitforexitandrun"]
        self.assertEqual(_stage_for(game, STEAM_CLIENT, "Braid", None, True)[0], "Starting Steam Linux Runtime…")

    def test_wine_helpers_are_not_the_game(self):
        game = [f"python3 {PROTON} waitforexitandrun s:\\steamapps\\common\\braid\\braid.exe",
                "c:\\windows\\system32\\wineboot.exe --init", "c:\\windows\\system32\\steam.exe braid.exe"]
        # proton's argv names braid.exe but is not braid; wineboot is setup
        self.assertEqual(_stage_for(game, [], "Braid", None, False)[0], "Preparing Windows compatibility layer…")
        self.assertEqual(_stage_for(game + ["braid.exe -no_launcher"], [], "Braid", None, False),
                         ("Launching Braid…", ""))   # as Wine shows it on lulu
        self.assertEqual(_stage_for(game + ["s:\\steamapps\\common\\battle ram\\ram.exe"], [], "Battle Ram",
                                    None, False), ("Launching Battle Ram…", ""))

    def test_steam_shader_compile_in_the_client(self):
        client = STEAM_CLIENT + ["/home/mudos/.local/share/steam/ubuntu12_64/fossilize_replay --master-process"]
        self.assertEqual(_stage_for(["aurelia play 1 --steam"], client, "X", None, True)[0], "Compiling Vulkan shaders…")
        self.assertEqual(_stage_for(["retroarch"], client, "X", None, False), ("", ""))



class ClientSignInStageTest(unittest.TestCase):
    """Steam's own sign-in read "Starting Steam Linux Runtime…" throughout."""

    def test_client_sign_in(self):
        stage, detail = _client_sign_in_stage("system:steam-client", "Steam sign-in")
        self.assertEqual(stage, "Opening Steam…")
        self.assertIn("Sign in on Steam's window", detail)

    def test_games_are_not(self):
        self.assertIsNone(_client_sign_in_stage("steam:400", "Portal"))
        self.assertIsNone(_client_sign_in_stage("system:settings", "Settings"))


class InstallingStageTest(unittest.TestCase):
    """Portal's first launch: Aurelia's own output, as the journal had it."""
    LOG = ["Launching Portal ...", "Platform: native Linux", "Installing Steam Linux Runtime 1.0 (scout) ..."]

    def test_while_installing(self):
        self.assertEqual(_installing_stage(self.LOG)[0], "Installing Steam Linux Runtime 1.0 (scout)…")

    def test_next_one(self):
        log = self.LOG + ["Installed Steam Linux Runtime 1.0 (scout)", "Installing Steam Linux Runtime 2.0 (soldier) ..."]
        self.assertEqual(_installing_stage(log)[0], "Installing Steam Linux Runtime 2.0 (soldier)…")

    def test_done(self):
        log = self.LOG + ["Installed Steam Linux Runtime 1.0 (scout)", "Running in Steam Linux Runtime 1.0 (scout)"]
        self.assertEqual(_installing_stage(log), ("", ""))

    def test_nothing(self):
        self.assertEqual(_installing_stage(["Launching Portal ...", "Platform: native Linux"]), ("", ""))




class QuitHelpersTest(unittest.TestCase):
    def test_wine_and_runtime_leftovers_are_helpers(self):
        from mudosd.launcher import helpers_only
        self.assertTrue(helpers_only(["pv-adverb", "winedevice.exe"]))
        self.assertTrue(helpers_only([]))

    def test_the_game_is_not(self):
        from mudosd.launcher import helpers_only
        self.assertFalse(helpers_only(["YookaLaylee64.e", "wineserver"]))
        self.assertFalse(helpers_only(["Amnesia"]))
        self.assertFalse(helpers_only(["python3"]))   # umu's launcher, or a game

class RedistStageTest(unittest.TestCase):
    """ProtonFixes' winetricks downloads say what and how much (B13)."""

    def test_download_named_with_size(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as home:
            cache = Path(home, ".cache/winetricks/directx9")
            cache.mkdir(parents=True)
            (cache / "directx_Jun2010_redist.exe").write_bytes(b"x" * 3_000_000)
            game = ["python3 /x/umu-run game.exe",
                    "/bin/sh /x/winetricks --unattended directx9",
                    f"curl -L -o {home}/.cache/winetricks/directx9/directx_Jun2010_redist.exe https://download.microsoft.com/x"]
            stage, detail = _stage_for(game, [], "Super Meat Boy", Path(home), False)
        self.assertEqual(stage, "Downloading DirectX (June 2010)…")
        self.assertTrue(detail.startswith("3 MB so far."), detail)

    def test_install_named(self):
        game = ["python3 /x/umu-run game.exe", "/bin/sh /x/protonfixes/winetricks --unattended vcrun2022"]
        self.assertEqual(_stage_for(game, [], "X", None, False)[0], "Installing Visual C++ 2015–2022…")


if __name__ == "__main__":
    unittest.main()
