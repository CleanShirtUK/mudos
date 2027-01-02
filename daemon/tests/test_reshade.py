"""Tests for MAKO Shaders / ReShade preset parsing, compilation, and search."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd import reshade
from mudosd.providers.base import ProviderError


class ReshadeTest(unittest.TestCase):
    def test_parse_reshade_ini(self):
        with tempfile.TemporaryDirectory() as d:
            ini = Path(d) / "preset.ini"
            ini.write_text(
                "; comment\n"
                "PreprocessorDefinitions=FOO=1,BAR=2\n"
                "Techniques=Vibrance@Vibrance.fx,CAS,UnknownTech@Missing.fx\n"
                "\n"
                "[Vibrance.fx]\n"
                "Vibrance=0.35\n"
                "ignored = not_a_number\n"
            )
            parsed = reshade.parse_reshade_ini(ini)
            self.assertEqual(
                parsed["techniques"],
                [("Vibrance", "Vibrance.fx"), ("CAS", ""), ("UnknownTech", "Missing.fx")],
            )
            self.assertEqual(parsed["defines"], {"FOO": "1", "BAR": "2"})
            self.assertEqual(parsed["uniforms"]["Vibrance.fx"]["Vibrance"], "0.35")

    def test_compile_vkbasalt_conf_resolves_and_reports_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            paths = SimpleNamespace(data=tmp / "data", home=tmp)
            # Populate cached upstream reshade-shaders pack.
            pack_fx = paths.data / "reshade/shaders/Shaders/LumaSharpen.fx"
            pack_fx.parent.mkdir(parents=True)
            pack_fx.write_text("// shader")
            (paths.data / "reshade/shaders/Textures").mkdir(parents=True)
            # Populate preset dir with one .fx and one .ini referencing built-in + pack + missing.
            preset = tmp / "preset"
            preset.mkdir()
            (preset / "CustomLook.fx").write_text("// custom")
            (preset / "look.ini").write_text(
                "Techniques=CustomLook@CustomLook.fx,LumaSharpen@LumaSharpen.fx,Vib@Vibrance.fx,Nope@Nope.fx\n"
            )

            conf, applied, skipped = reshade.compile_vkbasalt_conf(
                sharpening="cas",
                sharpness=0.55,
                antialiasing="smaa",
                builtin_effects=["hdr_look"],
                preset_dir=preset,
                home=tmp,
                paths=paths,
            )
            self.assertIn("enableOnLaunch = True", conf)
            self.assertIn("casSharpness = 0.55", conf)
            self.assertIn("smaa", conf)
            self.assertIn("makoHDRLook", conf)
            self.assertIn(str(preset / "CustomLook.fx"), conf)
            self.assertIn(str(pack_fx), conf)
            self.assertIn("makoVibrance", conf)
            self.assertIn("SMAA", applied)
            self.assertIn("CAS", applied)
            self.assertEqual(skipped, ["Nope@Nope.fx"])

    def test_safe_extract_zip_rejects_traversal(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            arc = tmp / "evil.zip"
            with zipfile.ZipFile(arc, "w") as zf:
                zf.writestr("../escape.ini", "bad")
            with self.assertRaises(ProviderError):
                reshade._safe_extract_zip(arc, tmp / "out")

    def test_search_presets_merges_gamebanana_and_github(self):
        gb = mock.create_autospec(reshade.gamebanana.GameBanana, instance=True)
        gb.search.return_value = ([{"id": "gamebanana:101", "name": "Crisp Look", "likes": 10}], False)
        gb.files.return_value = ("Crisp Look", [{"id": "1", "name": "crisp.ini", "size": 512}])

        def fake_http_json(url, timeout=10):
            if "search/repositories" in url:
                return {
                    "items": [
                        {
                            "full_name": "bob/game-reshade",
                            "name": "game-reshade",
                            "default_branch": "main",
                            "description": "Preset",
                            "stargazers_count": 7,
                            "owner": {"login": "bob"},
                        }
                    ]
                }
            if url.endswith("/contents/"):
                return []
            return [
                {
                    "type": "file",
                    "name": "clean.ini",
                    "sha": "abc",
                    "size": 256,
                    "download_url": "https://raw.githubusercontent.com/bob/game-reshade/main/clean.ini",
                }
            ]

        with (
            mock.patch("mudosd.reshade.gamebanana.GameBanana", return_value=gb),
            mock.patch("mudosd.reshade._http_json", side_effect=fake_http_json),
        ):
            items = reshade.search_presets("Test Game", "windows")
        self.assertEqual([i["source"] for i in items], ["gamebanana", "github"])
        self.assertEqual(items[0]["files"][0]["name"], "crisp.ini")
        self.assertEqual(items[0]["files"][0]["url"], "https://gamebanana.com/dl/1")
        self.assertIn(".ini", gb.search.call_args.kwargs["extensions"])
        self.assertEqual(gb.files.call_args.args[-1], gb.search.call_args.kwargs["extensions"])
        self.assertEqual(items[1]["files"][0]["name"], "clean.ini")

    def test_install_list_and_remove_preset(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            paths = SimpleNamespace(data=tmp / "data", home=tmp)

            def fake_dl(url, dest, max_bytes, *, allowed_hosts):
                dest.write_text("Techniques=Vibrance@Vibrance.fx\n")

            with mock.patch("mudosd.reshade._download_checked", side_effect=fake_dl):
                meta = reshade.install_preset(
                    paths, "steam:42", "gamebanana:101",
                    "https://files.gamebanana.com/crisp.ini", "crisp.ini",
                    name="Crisp Look", source="gamebanana", home=tmp,
                )
            self.assertEqual(meta["applied"], ["Vibrance"])
            listed = reshade.list_presets(paths, "steam:42")
            self.assertEqual(len(listed), 1)
            self.assertEqual(listed[0]["name"], "Crisp Look")
            self.assertTrue(reshade.remove_preset(paths, "steam:42", "gamebanana:101"))
            self.assertEqual(reshade.list_presets(paths, "steam:42"), [])
            # Verify JSON metadata written cleanly.
            self.assertIsInstance(json.dumps(meta), str)

    def test_mako_vkbasalt_shader_dir_discovery(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            local_dir = tmp / ".local/share/mako-render/vkbasalt-shaders"
            local_dir.mkdir(parents=True)
            (local_dir / "FakeHDR.fx").write_text("// hdr")
            dirs = reshade.mako_shader_dirs(tmp)
            self.assertIn(local_dir, dirs)
            tex_dirs = reshade.mako_texture_dirs(tmp)
            self.assertIn(local_dir, tex_dirs)
            # Local vkbasalt-shaders should take priority over legacy shaders dir.
            legacy_dir = tmp / ".local/share/mako-render/shaders"
            legacy_dir.mkdir(parents=True)
            dirs2 = reshade.mako_shader_dirs(tmp)
            self.assertLess(dirs2.index(local_dir), dirs2.index(legacy_dir))


if __name__ == "__main__":
    unittest.main()
