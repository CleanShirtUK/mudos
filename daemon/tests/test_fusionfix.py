import hashlib
import io
import json
import tempfile
import unittest
import urllib.request
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from mudosd import fusionfix
from mudosd.jobs import Job
from mudosd.mods import Mods
from mudosd.paths import Paths
from mudosd.providers.base import LaunchSpec

SAMPLE_INDEX = {
    "games": [
        {
            "id": "nfsc", "t": "Need for Speed: Carbon", "f": "Fusion Fix",
            "c": "/assets/art/nfsc/cover-400.webp", "p": ["pc"], "k": "wfp",
        },
        {
            "id": "gtaiv", "t": "Grand Theft Auto IV: The Complete Edition", "s": "GTA IV",
            "a": ["gta4", "gta iv", "eflc"], "c": "/assets/art/gtaiv/cover-400.webp",
            "p": ["pc"], "k": "fusionfix",
        },
        {
            "id": "re2classic", "t": "Resident Evil 2", "c": "/assets/art/re2classic/cover-400.webp",
            "p": ["pc"], "k": "fusionfix",
        },
        {
            "id": "alienisolation", "t": "Alien: Isolation", "p": ["pc"], "k": "snippets",
        },
        {
            "id": "burnout3", "t": "Burnout 3: Takedown", "p": ["ps2"], "k": "wfp",
        },
    ]
}


def make_page(slug="nfsc", *, download="/dev/WidescreenFixesPack/NFSCarbon.FusionFix.zip",
              name="NFSCarbon.FusionFix.zip", size=128, digest="sha256:" + "a" * 64,
              expired=False, desc="Fixes lost save progress &amp; widescreen."):
    info = {
        "repo": "ThirteenAG/WidescreenFixesPack",
        "run": {"sha": "662b7b7cf771cde8f4c47a69f93190b0b29b0a6e", "date": "2026-12-30T12:52:12Z"},
        "artifact": {"name": name, "size": size, "digest": digest, "expired": expired},
        "download": download,
    }
    return (
        f'<html><head><meta name="description" content="{desc}">'
        f'<script type="application/json" id="ff-dev-info">{json.dumps(info)}</script>'
        f'</head><body>'
        f'<img src="/assets/showcase/{slug}/main2.full.webp">'
        f'<img src="/assets/showcase/{slug}/main2.full.webp">'
        f'</body></html>'
    )


class FusionFixProviderTest(unittest.TestCase):
    def test_match_rules_and_filtering(self):
        client = fusionfix.FusionFix()
        with patch("mudosd.fusionfix._fetch_bytes", return_value=json.dumps(SAMPLE_INDEX).encode()):
            self.assertEqual(client.match("Need for Speed Carbon", "windows")["id"], "nfsc")
            self.assertEqual(client.match("Need for Speed Carbon", "linux")["id"], "nfsc")
            self.assertEqual(client.match("Grand Theft Auto IV", "windows")["id"], "gtaiv")
            self.assertEqual(client.match("GTA IV", "windows")["id"], "gtaiv")
            self.assertEqual(client.match("gta4", "windows")["id"], "gtaiv")
            self.assertIsNone(client.match("Resident Evil", "windows"))
            self.assertIsNone(client.match("Alien: Isolation", "windows"))
            self.assertIsNone(client.match("Burnout 3: Takedown", "windows"))
            self.assertIsNone(client.match("Burnout 3: Takedown", "ps2"))

    def test_parse_page_and_validation(self):
        entry = SAMPLE_INDEX["games"][0]
        parsed = fusionfix._parse_page("nfsc", entry, make_page())
        self.assertEqual(parsed["id"], "fusionfix:nfsc")
        self.assertEqual(parsed["name"], "Fusion Fix")
        self.assertEqual(parsed["author"], "ThirteenAG")
        self.assertEqual(parsed["version"], "2026-12-30 (662b7b7)")
        self.assertEqual(parsed["description"], "Fixes lost save progress & widescreen.")
        self.assertEqual(parsed["thumbnail"], "https://fusionfix.io/assets/art/nfsc/cover-400.webp")
        self.assertEqual(parsed["screenshots"], ["https://fusionfix.io/assets/showcase/nfsc/main2.full.webp"])
        self.assertFalse(parsed["expired"])

        expired_item = fusionfix._public_item(fusionfix._parse_page("nfsc", entry, make_page(expired=True)), {".zip"})
        self.assertEqual(expired_item["compatibility"], "incompatible")

        with self.assertRaises(ValueError):
            fusionfix._parse_page("nfsc", entry, make_page(download="/dev/../evil.zip"))
        with self.assertRaises(ValueError):
            fusionfix._parse_page("nfsc", entry, make_page(download="/other/NFSCarbon.FusionFix.zip"))

    def test_download_verifies_sha256_size_and_redirects(self):
        payload = b"hello fusionfix zip"
        sha = hashlib.sha256(payload).hexdigest()
        file_info = {
            "name": "NFSCarbon.FusionFix.zip",
            "size": len(payload),
            "sha256": sha,
            "download": "/dev/WidescreenFixesPack/NFSCarbon.FusionFix.zip",
        }

        class FakeOpener:
            def open(self, req, timeout=60):
                self.url = req.full_url
                return io.BytesIO(payload)

        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "ok.zip"
            with patch("urllib.request.build_opener", return_value=FakeOpener()):
                fusionfix.download(file_info, dest, lambda: None)
            self.assertEqual(dest.read_bytes(), payload)

            bad = Path(tmp) / "bad.zip"
            with patch("urllib.request.build_opener", return_value=FakeOpener()), self.assertRaisesRegex(ValueError, "checksum"):
                fusionfix.download({**file_info, "sha256": "0" * 64}, bad, lambda: None)

            short = Path(tmp) / "short.zip"
            with patch("urllib.request.build_opener", return_value=FakeOpener()), self.assertRaisesRegex(ValueError, "incomplete"):
                fusionfix.download({**file_info, "size": len(payload) + 5}, short, lambda: None)

        handler = fusionfix._FileRedirects()
        req = urllib.request.Request("https://fusionfix.io/dev/a/b.zip")
        self.assertIsNotNone(handler.redirect_request(
            req, None, 302, "Found", {},
            "https://productionresultssa10.blob.core.windows.net/actions-results/a.zip",
        ))
        self.assertIsNotNone(handler.redirect_request(
            req, None, 302, "Found", {},
            "https://objects.githubusercontent.com/a.zip",
        ))
        with self.assertRaisesRegex(ValueError, "unsupported address"):
            handler.redirect_request(req, None, 302, "Found", {}, "https://evil.example/a.zip")
        with self.assertRaisesRegex(ValueError, "unsupported address"):
            handler.redirect_request(req, None, 302, "Found", {}, "http://fusionfix.io/dev/a/b.zip")


class FusionFixModsIntegrationTest(unittest.IsolatedAsyncioTestCase):
    async def test_browse_detail_install_and_dll_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            install = root / "nfsc"
            install.mkdir()
            game = {
                "id": "local:nfsc", "title": "Need for Speed Carbon", "provider": "local",
                "platform": "windows", "installed": True, "install_path": str(install),
                "extra": {"needsSetup": False, "modPath": str(install)},
            }
            job = Job("mods:local:nfsc", "Fusion Fix", "mod")

            def submit(_gid, _name, _kind, work):
                job.work = work
                return job

            ctx = SimpleNamespace(
                paths=Paths(root, root), mode="console",
                library=SimpleNamespace(game=lambda _id: game),
                launcher=SimpleNamespace(current=None),
                jobs=SimpleNamespace(submit=submit),
            )
            mods = Mods(ctx)

            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as zf:
                zf.writestr("DINPUT8.dll", b"asi-loader")
                zf.writestr("d3d9.dll", b"proxy")
                zf.writestr("scripts/NFSCarbon.FusionFix.asi", b"fix")
            archive = buf.getvalue()
            digest = f"sha256:{hashlib.sha256(archive).hexdigest()}"
            html_page = make_page(size=len(archive), digest=digest).encode()

            def fake_fetch(url, *, limit, timeout=15, accept="*/*"):
                if url == fusionfix.INDEX_URL:
                    return json.dumps(SAMPLE_INDEX).encode()
                if url == f"{fusionfix.BASE}/games/nfsc/":
                    return html_page
                raise AssertionError(url)

            def fake_download(_file, dest, check):
                check()
                dest.write_bytes(archive)

            with (patch("mudosd.fusionfix._fetch_bytes", side_effect=fake_fetch),
                  patch("mudosd.fusionfix.download", side_effect=fake_download),
                  patch("mudosd.gamebanana._json", return_value={"_aRecords": [], "_aMetadata": {"_bIsComplete": True}})):
                categories = await mods.rpc_categories(game["id"])
                self.assertIn({"id": "fusionfix:fixes", "name": "Fixes", "count": 1, "source": "fusionfix"}, categories)

                pages = await mods.rpc_catalogue_page(game["id"])
                self.assertEqual(pages[0]["id"], "fusionfix")
                self.assertEqual(pages[0]["state"], "ready")
                item = pages[0]["items"][0]
                self.assertEqual(item["id"], "fusionfix:nfsc")
                self.assertFalse(item["chooseFile"])
                self.assertEqual(item["installed"], "")

                empty_query = await mods.rpc_catalogue_page(game["id"], query="unrelated-xyz", source="fusionfix")
                self.assertEqual(empty_query[0]["items"], [])

                detail = await mods.rpc_detail(game["id"], "fusionfix:nfsc")
                self.assertEqual(detail["version"], "2026-12-30 (662b7b7)")

                await mods.rpc_install_package(game["id"], "fusionfix:nfsc")
                await job.work(job)

                after = await mods.rpc_catalogue_page(game["id"], source="fusionfix")
                self.assertEqual(after[0]["items"][0]["installed"], "2026-12-30 (662b7b7)")

            spec = LaunchSpec(["/bin/true"], cwd=str(install))
            with patch("mudosd.mods.shutil.which", return_value="/usr/bin/bwrap"):
                mods.prepare(game, spec)
            self.assertEqual(spec.argv[:4], ["/usr/bin/bwrap", "--dev-bind", "/", "/"])
            self.assertEqual(spec.env.get("WINEDLLOVERRIDES"), "d3d9,dinput8=native,builtin")


if __name__ == "__main__":
    unittest.main()
