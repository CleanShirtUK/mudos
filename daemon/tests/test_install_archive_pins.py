"""Local fixtures for archive-pinned tools and doc-stripped installation."""

import hashlib
import io
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

INSTALL = (Path(__file__).resolve().parents[2] / "install.sh").read_text()
FETCH = re.search(r"(?m)^fetch\(\) .*\n", INSTALL).group(0)


@unittest.skipUnless(shutil.which("bsdtar"), "bsdtar is required to unpack the Galaxy archive")
class ArchivePinsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.prefix = self.root / "usr"
        self.tools = self.prefix / "lib/mudos/bin"
        self.tools.mkdir(parents=True)
        self.galaxy = self.prefix / "lib/mudos/comet/GalaxyCommunication.exe"
        self.galaxy.parent.mkdir(parents=True)
        self.galaxy.write_bytes(b"legacy Galaxy")
        for name in ("xodus-cli", "xodus-service"):
            path = self.tools / name
            path.write_bytes(b"legacy Xodus")
            path.chmod(0o755)
        self.zip = self.root / "galaxy.zip"
        self.tar = self.root / "xodus.tar.xz"
        self.log = self.root / "fetches"
        curl = self.root / "curl"
        curl.write_text("""#!/bin/bash
printf '%s\n' "${@: -1}" >> "$FETCH_LOG"
case "${@: -1}" in
    */dummy-service.zip) cp -- "$FIXTURE_GALAXY" "${@: -2:1}";;
    *) cp -- "$FIXTURE_XODUS" "${@: -2:1}";;
esac
""")
        curl.chmod(0o755)
        self.env = dict(os.environ, PREFIX=str(self.prefix), TOOLS_DIR=str(self.tools),
                        SRC=str(self.root / "source"), PATH=f"{self.root}:{os.environ['PATH']}",
                        FETCH_LOG=str(self.log), FIXTURE_GALAXY=str(self.zip), FIXTURE_XODUS=str(self.tar))

    def archive_script(self, version, galaxy_version, content):
        with zipfile.ZipFile(self.zip, "w") as archive:
            archive.writestr("GalaxyCommunication.exe", content + b" galaxy")
        with tarfile.open(self.tar, "w:xz") as archive:
            for name in ("xodus-cli", "xodus-service"):
                payload = content + name.encode()
                entry = tarfile.TarInfo(f"xodus-nexus-backend-{version}-linux-x86_64/{name}")
                entry.size = len(payload)
                entry.mode = 0o755
                archive.addfile(entry, io.BytesIO(payload))
        start = INSTALL.index("GALAXY=$PREFIX")
        end = INSTALL.index("\nfi\n\n# --- daemon, recipes, session", start)
        script = INSTALL[start:end]
        for variable, value in (
            ("GALAXY_VERSION", galaxy_version),
            ("GALAXY_SHA256", hashlib.sha256(self.zip.read_bytes()).hexdigest()),
            ("XODUS_VERSION", version),
            ("XODUS_SHA512", hashlib.sha512(self.tar.read_bytes()).hexdigest()),
        ):
            script = re.sub(fr"(?m)^{variable}=.*$", f"{variable}={value}", script)
        return script

    def run_script(self, script):
        return subprocess.run(["bash", "-eu", "-o", "pipefail", "-c", "log() { :; }\n" + FETCH + script],
                              env=self.env, capture_output=True, text=True, check=False)

    def assert_installed(self, payload):
        self.assertEqual(self.galaxy.read_bytes(), payload + b" galaxy")
        for name in ("xodus-cli", "xodus-service"):
            self.assertEqual((self.tools / name).read_bytes(), payload + name.encode())

    def test_existing_tools_upgrade_on_version_or_checksum_change(self):
        for index, (version, galaxy_version, payload) in enumerate((
            ("0.2.16", "v0.4.1", b"first"),
            ("0.2.17", "v0.4.2", b"version bump"),
            ("0.2.17", "v0.4.2", b"checksum bump"),
        ), start=1):
            script = self.archive_script(version, galaxy_version, payload)
            result = self.run_script(script)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assert_installed(payload)
            self.assertEqual(len(self.log.read_text().splitlines()), index * 2)
            # Identical pin is already installed, so no network/download.
            result = self.run_script(script)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(self.log.read_text().splitlines()), index * 2)

    def test_invalid_archive_checksum_leaves_existing_tools_alone(self):
        script = self.archive_script("0.2.16", "v0.4.1", b"new")
        script = re.sub(r"(?m)^GALAXY_SHA256=.*$", "GALAXY_SHA256=" + "0" * 64, script)
        result = self.run_script(script)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("checksum mismatch", result.stderr)
        self.assertEqual(self.galaxy.read_bytes(), b"legacy Galaxy")
        self.assertFalse(self.galaxy.with_suffix(".exe.pin").exists())

    def test_doc_copy_handles_missing_and_present_source(self):
        start = INSTALL.index('if [[ -f "$SRC/docs/architecture.md" ]]')
        end = INSTALL.index("\nfi", start) + len("\nfi")
        script = INSTALL[start:end]
        result = self.run_script(script)
        self.assertEqual(result.returncode, 0, result.stderr)
        source = self.root / "source/docs/architecture.md"
        source.parent.mkdir(parents=True)
        source.write_text("Architecture")
        result = self.run_script(script)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.prefix / "share/doc/mudos/architecture.md").read_text(), "Architecture")
