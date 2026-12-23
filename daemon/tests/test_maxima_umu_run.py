"""system/lib/mudos-maxima-umu-run: the import Maxima repeats is skipped only
when the prefix has all of it; everything else reaches umu-run."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

WRAPPER = Path(__file__).resolve().parents[2] / "system/lib/mudos-maxima-umu-run"
CONHOST = "C:/Windows/System32/conhost.exe"
KEYS = {
    r"Software\Electronic Arts\EA Desktop": {"InstallSuccessful": "true"},
    r"Software\Origin": {"InstallSuccessful": "true", "ClientPath": CONHOST},
    r"Software\Wow6432Node\Origin": {"InstallSuccessful": "true", "ClientPath": CONHOST, "OriginPath": CONHOST},
}


def esc(text: str) -> str:
    return text.replace("\\", "\\\\")


def reg_file(keys: dict) -> str:
    out = "Windows Registry Editor Version 5.00\n\n"
    for key, values in keys.items():
        out += f"[HKEY_LOCAL_MACHINE\\{key}]\n"
        out += "".join(f'"{n}"="{esc(v)}"\n\n' for n, v in values.items())
    return out


def system_reg(keys: dict) -> str:
    out = "WINE REGISTRY Version 2\n;; All keys relative to \\\\Machine\n\n"
    for key, values in keys.items():
        out += f"[{esc(key)}] 1798024206\n#time=1dd92ce2a438a2c\n"
        out += "".join(f'"{n}"="{esc(v)}"\n' for n, v in sorted(values.items())) + "\n"
    return out


class MaximaUmuRunTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.prefix = self.dir / "prefix"
        self.prefix.mkdir()
        umu = self.dir / "umu-run"
        umu.write_text('#!/bin/sh\nprintf "%s|" "$@" > "$OUT"\nexit 7\n')
        umu.chmod(0o755)

    def run_it(self, *args: str) -> tuple[int, str]:
        out = self.dir / "ran"
        out.unlink(missing_ok=True)
        env = {**os.environ, "PATH": f"{self.dir}:{os.environ['PATH']}", "OUT": str(out),
               "WINEPREFIX": str(self.prefix)}
        rc = subprocess.run([str(WRAPPER), *args], env=env, check=False).returncode
        return rc, out.read_text() if out.exists() else ""

    def import_(self, text: str, installed: str | None) -> bool:
        """Whether umu-run was started for this import."""
        reg = self.dir / "wine.reg"
        reg.write_text(text)
        target = self.prefix / "system.reg"
        target.unlink(missing_ok=True)
        if installed is not None:
            target.write_text(installed)
        rc, ran = self.run_it("regedit", "/S", str(reg))
        self.assertEqual((rc, ran), (7, f"regedit|/S|{reg}|") if ran else (0, ""))
        return bool(ran)

    def test_skipped_when_the_prefix_has_every_value(self):
        self.assertFalse(self.import_(reg_file(KEYS), system_reg(KEYS)))

    def test_a_new_prefix_gets_the_import(self):
        self.assertTrue(self.import_(reg_file(KEYS), None))
        self.assertTrue(self.import_(reg_file(KEYS), system_reg({})))

    def test_one_missing_or_different_value_imports(self):
        for key, name in ((k, n) for k, values in KEYS.items() for n in values):
            with self.subTest(key=key, name=name):
                without = {k: {n: v for n, v in vs.items() if (k, n) != (key, name)} for k, vs in KEYS.items()}
                self.assertTrue(self.import_(reg_file(KEYS), system_reg(without)))
                changed = {k: {n: "x" if (k, n) == (key, name) else v for n, v in vs.items()} for k, vs in KEYS.items()}
                self.assertTrue(self.import_(reg_file(KEYS), system_reg(changed)))

    def test_paths_with_backslashes_compare(self):
        keys = {r"SOFTWARE\EA Games\NFS": {"Install Dir": "Z:\\home\\mudos\\Games\\ea\\NFS\\"}}
        self.assertFalse(self.import_(reg_file(keys), system_reg(keys)))

    def test_what_it_does_not_understand_is_imported(self):
        for extra in ('"Count"=dword:00000001\n', "[-HKEY_LOCAL_MACHINE\\Software\\Origin]\n",
                      '[HKEY_CURRENT_USER\\Software\\Origin]\n"a"="b"\n'):
            with self.subTest(extra):
                self.assertTrue(self.import_(reg_file(KEYS) + extra, system_reg(KEYS)))

    def test_the_game_gets_its_browser_back(self):
        (self.dir / "umu-run").write_text('#!/bin/sh\necho "${BROWSER-unset} ${MUDOS_GAME_BROWSER-unset}" > "$OUT"\n')
        for given, want in (("/bin/open", "/bin/open unset"), ("", "unset unset"), (None, "/none unset")):
            env = {"BROWSER": "/none"} | ({} if given is None else {"MUDOS_GAME_BROWSER": given})
            with self.subTest(given), mock.patch.dict(os.environ, env):
                self.assertEqual(self.run_it("/games/a.exe")[1].strip(), want)

    def test_other_commands_reach_umu_run(self):
        self.assertEqual(self.run_it("/games/a b.exe", "-x"), (7, "/games/a b.exe|-x|"))


if __name__ == "__main__":
    unittest.main()
