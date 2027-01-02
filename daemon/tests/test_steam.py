import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from mudosd.providers import steam


class QuietClientTest(unittest.IsolatedAsyncioTestCase):
    async def test_audio_is_disabled_only_in_the_background_unit(self):
        with tempfile.TemporaryDirectory() as tmp:
            provider = steam.SteamProvider(SimpleNamespace(paths=SimpleNamespace(home=Path(tmp))))
            provider._clear_client_unit = mock.AsyncMock()
            with mock.patch.object(steam.procutil, "run", new_callable=mock.AsyncMock) as run:
                await provider._start_client()
            argv = run.await_args.args[0]
            self.assertEqual(argv[-2:], ["steam", "-silent"])
            for key in ("SDL_AUDIODRIVER", "PULSE_SERVER", "PIPEWIRE_REMOTE", "ALSA_CONFIG_PATH"):
                self.assertTrue(any(arg.startswith(f"--setenv={key}=") for arg in argv))
                self.assertNotIn(key, provider._env())

    def test_user_notifications_overridden_and_missing_friends_created(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "userdata/123/config/localconfig.vdf"
            path.parent.mkdir(parents=True)
            path.write_text('"UserLocalConfigStore"\n{\n"system"\n{\n"PlaySoundOnToast" "1"\n"Other" "1"\n}\n}\n')
            steam._quiet_client(Path(tmp))
            first = path.read_text()
            steam._quiet_client(Path(tmp))
            self.assertEqual(path.read_text(), first)
            self.assertIn('"Other" "1"', first)
            self.assertIn('"PlaySoundOnToast" "0"', first)
            self.assertIn('"DisableAllToasts"\t\t"1"', first)
            self.assertIn('"Sounds_PlayMessage"\t\t"0"', first)
            self.assertIn('"Notifications_ShowInGame"\t\t"0"', first)
