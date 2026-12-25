"""An image's prebuilt shell and RetroArch are used only beside their libraries."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "builds/common/prebuilt.sh"


class PrebuiltCheckTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.links = self.dir / "links"
        self.links.write_text("libc.so.6 => /usr/lib/libc.so.6 (0x1)\n")
        # pacman -Q <pkg>: what this "console" has installed; ldd -r: how its loader answers.
        self.tool("pacman", 'case "$2" in qt6-base) echo "qt6-base 6.12.1-2";; '
                            'mesa) echo "mesa 26.3.3-1";; *) exit 1;; esac')
        self.tool("ldd", f'cat "{self.links}"')
        for name in ("mudos-shell", "retroarch-mudos"):
            (self.dir / name).write_bytes(b"\x7fELF")
        self.env = {**os.environ, "PATH": f"{self.dir}:{os.environ['PATH']}"}

    def tool(self, name: str, body: str) -> None:
        (self.dir / name).write_text(f"#!/bin/sh\n{body}\n")
        (self.dir / name).chmod(0o755)

    def check(self, deps: str) -> int:
        f = self.dir / "deps"
        f.write_text(deps)
        return subprocess.run(["bash", str(SCRIPT), "check", str(f)], env=self.env,
                              capture_output=True).returncode

    def test_a_newer_library_that_still_fits_passes(self):
        # mesa was rebuilt the day after the image was made.
        self.assertEqual(self.check("qt6-base 6.12.1-2\nmesa 26.3.2-3\n"), 0)

    def test_another_qt_or_a_missing_package_fails(self):
        self.assertNotEqual(self.check("qt6-base 6.12.0-1\n"), 0)
        self.assertNotEqual(self.check("qt6-base 6.12.1-2\njack2 1.9.22-2\n"), 0)

    def test_a_library_or_symbol_the_console_lacks_fails(self):
        for line in ("\tlibavcodec.so.63 => not found",
                     "/x/retroarch-mudos: /usr/lib/libc.so.6: version `GLIBC_2.45' not found (required by /x)",
                     "undefined symbol: SDL_New\t(/x/mudos-shell)",
                     "symbol f, version V_2 not defined in file liba.so.1 with link time reference\t(/x)"):
            self.links.write_text(line + "\n")
            self.assertNotEqual(self.check("qt6-base 6.12.1-2\n"), 0, line)

    def test_an_empty_record_or_a_missing_program_fails(self):
        self.assertNotEqual(self.check(""), 0)
        (self.dir / "mudos-shell").unlink()
        self.assertNotEqual(self.check("qt6-base 6.12.1-2\n"), 0)

    @unittest.skipUnless(shutil.which("gcc") and shutil.which("ldd"), "needs gcc")
    def test_the_real_loader_finds_a_symbol_that_is_gone(self):
        (self.dir / "ldd").unlink()
        lib, src = self.dir / "liba.so.1", self.dir / "a.c"

        def build(code: str, *args: str) -> None:
            src.write_text(code)
            subprocess.run(["gcc", str(src), *args], check=True, capture_output=True)
        build("int f(void){return 1;}", "-shared", "-fPIC", "-Wl,-soname,liba.so.1", "-o", str(lib))
        for name in ("mudos-shell", "retroarch-mudos"):
            build("int f(void); int main(void){return f();}", str(lib), f"-Wl,-rpath,{self.dir}",
                  "-o", str(self.dir / name))
        self.assertEqual(self.check("qt6-base 6.12.1-2\n"), 0)
        build("int g(void){return 1;}", "-shared", "-fPIC", "-Wl,-soname,liba.so.1", "-o", str(lib))
        self.assertNotEqual(self.check("qt6-base 6.12.1-2\n"), 0)


class ImageKeepsTheModesTest(unittest.TestCase):
    def programs(self, folder: Path) -> subprocess.CompletedProcess:
        return subprocess.run(["bash", str(SCRIPT), "programs", str(folder)], capture_output=True, text=True)

    def test_a_program_that_is_not_executable_stops_the_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "deps").write_text("qt6-base 1\n")
            (folder / "mudos-shell").write_bytes(b"\x7fELF\x02")
            (folder / "mudos-shell").chmod(0o755)
            done = self.programs(folder)
            self.assertEqual((done.returncode, done.stdout), (0, "mudos-shell\n"))
            (folder / "mudos-shell").chmod(0o644)
            self.assertNotEqual(self.programs(folder).returncode, 0)

    def test_the_build_names_the_modes_and_looks_at_the_result(self):
        text = (ROOT / "builds/build-iso.sh").read_text()
        modes = text.index('file_permissions["/opt/mudos-src/prebuilt/%s"]="0:0:755"')
        made = text.rindex("mkarchiso -v")
        look = text.index('programs "$BUILD_WORK/x86_64/airootfs/opt/mudos-src/prebuilt"')
        self.assertLess(modes, made)
        self.assertLess(made, look)

    def test_the_source_copys_scripts_are_run_with_bash(self):
        # The image's copy of the source has no modes either.
        for name in ("install.sh", "builds/common/mudos-live-installer"):
            for line in (ROOT / name).read_text().splitlines():
                if "configure-signed-repo.sh" in line and "=" not in line:
                    self.assertIn("bash", line, name)
        self.assertIn('run(["bash", str(configure_repo)', (ROOT / "builds/common/mudos-live-installer").read_text())

    def test_no_git_advice_on_the_players_screen(self):
        for tool in ("aurelia", "inputplumber"):
            text = (ROOT / f"builds/common/{tool}/build.sh").read_text()
            self.assertIn("git -c advice.detachedHead=false clone", text)


class InstallUsesThemOnlyForTheirSourceTest(unittest.TestCase):
    def test_install_compares_the_source_and_the_packages(self):
        text = (ROOT / "install.sh").read_text()
        self.assertIn('cmp -s "$SRC/prebuilt/source" "$SRC/.mudos-release"', text)
        self.assertIn('prebuilt.sh" check "$SRC/prebuilt/deps"', text)
        self.assertIn('if [[ $BUILD == 1 && $PREBUILT == 0 ]]; then', text)

    def test_retroarch_links_no_jack(self):
        self.assertIn("--disable-jack", (ROOT / "builds/common/retroarch/build.sh").read_text())


if __name__ == "__main__":
    unittest.main()
