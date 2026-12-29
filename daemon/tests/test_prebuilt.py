"""An image's prebuilt shell and RetroArch are used only beside their libraries."""
import os
import re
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
        return subprocess.run(["bash", str(SCRIPT), "check", str(f)], check=False, env=self.env,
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
        return subprocess.run(["bash", str(SCRIPT), "programs", str(folder)], check=False, capture_output=True, text=True)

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

    def test_the_bc250_setup_runs_from_a_copy_without_modes(self):
        """All of setup-bc250.sh, from files at 644, on a stand-in system."""
        with tempfile.TemporaryDirectory() as tmp:
            top, tools = Path(tmp) / "root", Path(tmp) / "tools"
            src = Path(tmp) / "src/builds/bc250"
            shutil.copytree(ROOT / "builds/bc250", src)
            for path in src.rglob("*"):
                if path.is_file():
                    path.chmod(0o644)
                    if path.suffix == ".sh":        # its folders on this PC: the stand-in's
                        path.write_text(re.sub(r"(?<![\w}$.])/(etc|usr|boot|var)/", rf"{top}/\1/", path.read_text()))
            for name in ("etc/default", "etc/pacman.d/gnupg", "etc/modules-load.d", "etc/systemd/system", "usr/lib/mudos", "boot", "var/lib/mudos"):
                (top / name).mkdir(parents=True)
            (top / "etc/pacman.conf").write_text("[core]\nServer = x\n")
            (top / "etc/default/limine").write_text('KERNEL_CMDLINE[default]="quiet"\n')
            tools.mkdir()
            for name in ("pacman", "pacman-key", "systemctl", "usermod", "modprobe", "limine-update", "sync", "sudo"):
                (tools / name).write_text("#!/bin/sh\nexit 0\n")
                (tools / name).chmod(0o755)
            done = subprocess.run(["bash", str(src / "setup-bc250.sh")], check=False, capture_output=True, text=True,
                                  env={**os.environ, "PATH": f"{tools}:{os.environ['PATH']}"})
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn("profile configured", done.stdout)
            self.assertIn("[mudos-bc250]", (top / "etc/pacman.conf").read_text())
            self.assertTrue(os.access(top / "usr/lib/mudos/bc250-cores", os.X_OK))

    def test_no_script_of_the_source_is_run_by_its_mode(self):
        direct = re.compile(r"""^\s*(?:(?:if|then|else|!|exec|sudo -u \S+|finish during .* --)\s+)*"?\$\{?(?:SRC|HERE\w*|PROFILE_SCRIPT|here)\b""")
        for path in (ROOT / "install.sh", *ROOT.glob("builds/*/setup-*.sh"), *ROOT.glob("builds/common/*/build.sh")):
            for line in path.read_text().splitlines():
                self.assertIsNone(direct.match(line), f"{path.name}: {line}")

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
            self.assertIn('exec 9>"$cache/.$tag.lock"', text)
            self.assertIn("flock 9", text)
            self.assertIn('mv -T "$tmp" "$src"', text)

    def test_broken_clone_is_replaced_atomically_with_stall_timeouts(self):
        for tool, env_extra in (
            ("aurelia", {}),
            ("inputplumber", {"MUDOS_INPUTPLUMBER_VERSION": "0.86.1-1"}),
        ):
            with self.subTest(tool=tool), tempfile.TemporaryDirectory() as tmp:
                top = Path(tmp)
                out = top / "out"
                cache = top / "cache"
                tag = (ROOT / "builds/common/aurelia/version").read_text().strip() if tool == "aurelia" else "v0.86.1"
                broken = cache / tag
                (broken / ".git").mkdir(parents=True)
                (broken / "partial-garbage").write_text("leftover")

                git_log = top / "git.log"
                fake_git = top / "git"
                fake_git.write_text(f"""#!/usr/bin/env bash
printf '%s\\n' "$*" >> "{git_log}"
if [[ "$*" == *" rev-parse --verify HEAD"* ]]; then
    dir=""
    while [[ $# -gt 0 ]]; do
        if [[ $1 == -C ]]; then dir=$2; shift 2; else shift; fi
    done
    [[ -f "$dir/.git/VALID_HEAD" ]] && exit 0 || exit 128
fi
if [[ "$*" == *" clone "* ]]; then
    dest="${{@: -1}}"
    [[ "$dest" == "{cache}/.clone."* ]] || {{ echo "not staging dir: $dest" >&2; exit 2; }}
    if [[ "${{FAKE_CLONE_FAIL:-0}}" == "1" ]]; then
        echo partial > "$dest/half"
        exit 1
    fi
    mkdir -p "$dest/.git" "$dest/target/release"
    touch "$dest/.git/VALID_HEAD"
    echo bin > "$dest/target/release/{tool}"
    exit 0
fi
exit 0
""")
                fake_git.chmod(0o755)
                fake_cargo = top / "cargo"
                fake_cargo.write_text("#!/bin/sh\nexit 0\n")
                fake_cargo.chmod(0o755)

                env = {**os.environ, **env_extra, "PATH": f"{top}:{os.environ['PATH']}"}
                # First: failed clone cleans up temp dir and leaves no broken $src.
                fail = subprocess.run(
                    ["bash", str(ROOT / f"builds/common/{tool}/build.sh"), str(out), str(cache)],
                    check=False, env={**env, "FAKE_CLONE_FAIL": "1"},
                    capture_output=True, text=True,
                )
                self.assertNotEqual(fail.returncode, 0)
                self.assertFalse(broken.exists())
                self.assertEqual(list(cache.glob(".clone.*")), [])

                # Recreate broken clone, then succeed: wiped, cloned into sibling temp, moved atomically.
                (broken / ".git").mkdir(parents=True)
                (broken / "partial-garbage").write_text("leftover")
                git_log.write_text("")
                ok = subprocess.run(
                    ["bash", str(ROOT / f"builds/common/{tool}/build.sh"), str(out), str(cache)],
                    check=False, env=env, capture_output=True, text=True,
                )
                self.assertEqual(ok.returncode, 0, ok.stderr)
                self.assertFalse((broken / "partial-garbage").exists())
                self.assertTrue((broken / ".git/VALID_HEAD").is_file())
                self.assertEqual(list(cache.glob(".clone.*")), [])
                log_text = git_log.read_text()
                clone_line = next(line for line in log_text.splitlines() if " clone " in line)
                self.assertIn("http.lowSpeedLimit=1000", clone_line)
                self.assertIn("http.lowSpeedTime=60", clone_line)
                self.assertIn(f"{cache}/.clone.", clone_line)
                self.assertTrue((out / tool).is_file())
                self.assertTrue((out / f"{tool}.version").is_file())


class InstallUsesThemOnlyForTheirSourceTest(unittest.TestCase):
    def test_install_compares_the_source_and_the_packages(self):
        text = (ROOT / "install.sh").read_text()
        self.assertIn('cmp -s "$SRC/prebuilt/source" "$release"', text)
        self.assertIn('prebuilt.sh" check-bin "$shell_deps" "${shell_bins[@]}"', text)
        self.assertIn('prebuilt.sh" check-bin "$SRC/prebuilt/retroarch.deps" "$SRC/prebuilt/retroarch-mudos"', text)
        self.assertIn('if [[ $BUILD == 1 && $PREBUILT == 0 ]]; then', text)

    def test_a_second_try_of_the_install_still_uses_them(self):
        """Late in the install, .mudos-release says {} until the end."""
        text = (ROOT / "install.sh").read_text()
        block = text[text.index("PREBUILT=0\n"):text.index("        PREBUILT=1\n")] + "        PREBUILT=1\n    fi\nfi\necho $PREBUILT\n"
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp)
            (src / "prebuilt").mkdir()
            (src / "builds/common").mkdir(parents=True)
            (src / "builds/common/prebuilt.sh").write_text("exit 0\n")
            (src / "prebuilt/source").write_text('{"commit": "a"}')
            (src / "prebuilt/mudos-shell").write_bytes(b"bin")
            (src / "prebuilt/mudos-shell").chmod(0o755)
            (src / "prebuilt/shell.deps").write_text("glibc 2.44\n")

            def used(**files):
                for name, said in files.items():
                    (src / (".mudos-release" + name.removeprefix("now").replace("_", "."))).write_text(said)
                return subprocess.run(["bash", "-euc", f'SRC={src}; RECORD=$SRC/.mudos-release; BUILD=1\n{block}'],
                                      check=False, capture_output=True, text=True).stdout.strip()
            self.assertEqual(used(now='{"commit": "a"}'), "1")
            self.assertEqual(used(now="{}", _new='{"commit": "a"}'), "1")
            self.assertEqual(used(now='{"commit": "a"}', _new='{"commit": "b"}'), "0")

    def test_each_other_program_is_looked_at_too(self):
        text = (ROOT / "install.sh").read_text()
        for name in ("inputplumber", "mudos-inputd", "aurelia"):
            self.assertIn(f'prebuilt.sh" loads "$SRC/prebuilt/{name}"', text)

    def retroarch(self, stamp: str) -> tuple[int, str]:
        """build.sh with that stamp and FFmpeg 63.5.100; 0 is "nothing to compile"."""
        with tempfile.TemporaryDirectory() as tmp:
            top = Path(tmp)
            for name, body in (("pkg-config", "echo 63.5.100"), ("curl", "exit 9"), ("retroarch-mudos", "exit 0")):
                (top / name).write_text(f"#!/bin/sh\n{body}\n")
                (top / name).chmod(0o755)
            (top / "retroarch-mudos.build").write_text(stamp + "\n")
            done = subprocess.run(["bash", str(ROOT / "builds/common/retroarch/build.sh"), str(top / "retroarch-mudos"),
                                   str(top / "cache")], check=False, env={**os.environ, "PATH": f"{top}:{os.environ['PATH']}"},
                                  capture_output=True)
            return done.returncode, (top / "retroarch-mudos.build").read_text().strip()

    def test_the_last_releases_retroarch_is_not_compiled_again(self):
        import hashlib
        build_sh = ROOT / "builds/common/retroarch/build.sh"
        text = build_sh.read_text()
        self.assertIn("--disable-sixel", text)
        # Current revision with --disable-sixel is reused without recompiling.
        options = ["--prefix=/usr", "--enable-vulkan", "--enable-sdl2", "--disable-qt", "--disable-jack", "--disable-sixel"]
        payload = ("1\n" + "\n".join(options) + "\n").encode()
        for patch in sorted((ROOT / "builds/common/retroarch").glob("*.patch")):
            payload += patch.read_bytes()
        rev = hashlib.sha256(payload).hexdigest()
        stamp = f"1.22.2 {rev} 63"
        self.assertEqual(self.retroarch(stamp), (0, stamp))
        # Old revision (without --disable-sixel) or wrong FFmpeg major rebuilds once.
        old = "1.22.2 21b1240644acbd8bd93fd551b4a08491e8fe3b215b4edf252178aca26d6db654 "
        for other in (old + "63.4.100", f"1.22.2 {rev} 62", ""):
            self.assertNotEqual(self.retroarch(other)[0], 0, other)

    def test_no_download_can_stand_still_for_ever(self):
        for name in ("install.sh", "builds/common/retroarch/build.sh", "desktop/install-desktop.sh"):
            for line in (ROOT / name).read_text().splitlines():
                if "curl " in line and "--retry" in line:
                    self.assertIn("--retry-all-errors", line)
                    self.assertIn("--connect-timeout 30", line)
                    self.assertIn("--speed-limit 1000", line)
                    self.assertIn("--speed-time 60", line)     # GitHub may think for a while
            self.assertNotIn("curl -fsSL --retry 3 -o", (ROOT / name).read_text())

    def test_native_emulator_download_sets_stall_timeouts(self):
        import asyncio
        import hashlib
        import sys
        from types import SimpleNamespace
        from unittest import mock

        sys.path.insert(0, str(ROOT / "daemon"))
        from mudosd import native_emulators

        with tempfile.TemporaryDirectory() as tmp:
            data = b"\x7fELF\x02\x01\x01\x00AI\x02\x00" + b"\x00" * 16
            digest = hashlib.sha256(data).hexdigest()
            system = SimpleNamespace(
                id="demo", title="Demo",
                emulator={"native": {
                    "url": "https://github.com/example/emu/releases/download/v1.0/emu.AppImage",
                    "sha256": digest,
                }},
            )
            paths = SimpleNamespace(data=Path(tmp))
            job = SimpleNamespace(update=lambda **_kw: None)
            seen: list[list[str]] = []

            async def fake_run(cmd, timeout=None):
                seen.append(list(cmd))
                out = Path(cmd[cmd.index("--output") + 1])
                out.write_bytes(data)

            with mock.patch.object(native_emulators.procutil, "run", fake_run):
                asyncio.run(native_emulators.install(paths, system, job))

        self.assertEqual(len(seen), 1)
        cmd = seen[0]
        self.assertIn("--connect-timeout", cmd)
        self.assertIn("--speed-limit", cmd)
        self.assertIn("--speed-time", cmd)

    def test_retroarch_links_no_jack(self):
        self.assertIn("--disable-jack", (ROOT / "builds/common/retroarch/build.sh").read_text())

    def test_check_bin_validates_qt_and_loader(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            links = d / "links"
            links.write_text("libc.so.6 => /usr/lib/libc.so.6 (0x1)\n")
            (d / "pacman").write_text('#!/bin/sh\ncase "$2" in qt6-base) echo "qt6-base 6.12.1-2";; *) exit 1;; esac\n')
            (d / "pacman").chmod(0o755)
            (d / "ldd").write_text(f'#!/bin/sh\ncat "{links}"\n')
            (d / "ldd").chmod(0o755)
            bin_path = d / "mudos-shell"
            bin_path.write_bytes(b"\x7fELF")
            bin_path.chmod(0o755)
            deps = d / "shell.deps"
            deps.write_text("qt6-base 6.12.1-2\n")
            env = {**os.environ, "PATH": f"{d}:{os.environ['PATH']}"}
            self.assertEqual(subprocess.run(["bash", str(SCRIPT), "check-bin", str(deps), str(bin_path)],
                                            check=False, env=env, capture_output=True).returncode, 0)
            deps.write_text("qt6-base 6.12.0-1\n")
            self.assertNotEqual(subprocess.run(["bash", str(SCRIPT), "check-bin", str(deps), str(bin_path)],
                                               check=False, env=env, capture_output=True).returncode, 0)
            deps.write_text("qt6-base 6.12.1-2\n")
            links.write_text("undefined symbol: MissingSym (/x/mudos-shell)\n")
            self.assertNotEqual(subprocess.run(["bash", str(SCRIPT), "check-bin", str(deps), str(bin_path)],
                                               check=False, env=env, capture_output=True).returncode, 0)

    def test_install_checks_installed_stamps_and_release_wires_prebuilt(self):
        install = (ROOT / "install.sh").read_text()
        self.assertIn("shell.stamp", install)
        self.assertIn("shell.deps", install)
        self.assertIn("check-bin", install)
        self.assertIn("inputplumber.patches", install)
        self.assertIn("mudos-inputd.stamp", install)
        release = (ROOT / "builds/release.sh").read_text()
        self.assertIn("--no-prebuilt", release)
        self.assertIn("builds/common/build-prebuilt.sh", release)
        self.assertIn('manifest["prebuilt"]', release)


if __name__ == "__main__":
    unittest.main()
