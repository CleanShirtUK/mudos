"""bc250-cu-apply against a stand-in umr that keeps the registers' values: the
writes it makes, when it refuses, and this board's own stock cores."""

import importlib.machinery
import importlib.util
import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "builds/bc250/bc250-cu-apply"
CC = "mmCC_GC_SHADER_ARRAY_CONFIG"

# A register per bank ("-b se sh"), a file each; a global write goes to all.
FAKE_UMR = """#!/usr/bin/env bash
echo "$*" >> "$UMR_LOG"
reg=${2##*.}; [[ "$1" == -r ]] && b=$3$4$5 || b=$4$5$6
case "$*" in
  -r*gfx1013*) [[ -n "$UMR_NO_1013" ]] && { echo "[ERROR]: unknown asic block 0x1"; exit 1; } ;;
  -w*mmRLC_PG_ALWAYS_ON_WGP_MASK*) [[ -n "$UMR_FAIL_RLC" ]] && echo "[ERROR]: write failed" ;;
esac
if [[ "$1" == -r ]]; then
  [[ -n "$UMR_FAIL_CC" && "$reg" == mmCC* ]] && { echo "[ERROR]: read failed"; exit 1; }
  echo "gfx1013.$reg => $(cat "$UMR_REGS/$reg$b" 2>/dev/null || echo 0x00000007)"
elif [[ -n "$b" ]]; then echo "$3" > "$UMR_REGS/$reg$b"
else for f in "$UMR_REGS/$reg"-b*; do [[ -e "$f" ]] && echo "$3" > "$f"; done; fi
exit 0
"""
BANKS = ("00", "01", "10", "11")


class CuApply(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        (self.d / "bin").mkdir()
        (self.d / "regs").mkdir()
        umr = self.d / "bin" / "umr"
        umr.write_text(FAKE_UMR)
        umr.chmod(0o755)
        self.conf = self.d / "cu.conf"
        self.log = self.d / "umr.log"
        self.factory = self.d / "state/factory.json"
        self.changed = self.d / "run/changed"
        self.board(0x07, 0x07, 0x07, 0x07)

    def board(self, *masks):
        """The registers as this board starts: harvest bits set for what is off."""
        self.changed.unlink(missing_ok=True)
        for bank, mask in zip(BANKS, masks, strict=True):
            (self.d / "regs" / f"{CC}-b{bank}").write_text(f"0x{(~mask & 0x1f) << 16 | 0xffe00000:08x}\n")

    def run_tool(self, masks, *args, **env):
        self.conf.write_text(f"# x\nBC250_WGP_MASKS={masks}\n")
        self.log.write_text("")
        full = {**os.environ, "PATH": f"{self.d / 'bin'}:{os.environ['PATH']}", "BC250_CU_CONF": str(self.conf),
                "UMR_LOG": str(self.log), "UMR_REGS": str(self.d / "regs"), "BC250_CU_FACTORY": str(self.factory),
                "BC250_CU_CHANGED": str(self.changed),
                "BC250_CU_DRI": str(self.d / "no-dri"), **env}         # not this computer's own GPU
        full.pop("UMR_ASIC", None)
        proc = subprocess.run([sys.executable, str(TOOL), *args], env=full, capture_output=True, text=True, check=False)
        return proc.returncode, proc.stdout, self.log.read_text().splitlines()

    def recorded(self):
        return json.loads(self.factory.read_text())["masks"]

    def spi(self, calls):
        return [c.split()[2] for c in calls if c.startswith("-w") and "mmSPI_PG" in c]

    def test_unlock_all(self):
        code, out, calls = self.run_tool("0x1f,0x1f,0x1f,0x1f")
        self.assertEqual(code, 0, out)
        self.assertIn("40 of 40", out)
        writes = [c for c in calls if c.startswith("-w")]
        self.assertEqual(len(writes), 1 + 4 * 2 + 1)
        self.assertEqual(writes[-1], "-w cyan_skillfish.gfx1013.mmRLC_PG_ALWAYS_ON_WGP_MASK 0x1f")
        self.assertIn("-w cyan_skillfish.gfx1013.mmSPI_PG_ENABLE_STATIC_WGP_MASK 0x1f -b 1 1 0xffffffff", writes)

    def test_the_factorys_cores_are_read_before_anything_is_cleared(self):
        self.board(0x1D, 0x1F, 0x0F, 0x1F)
        code, out, calls = self.run_tool("0x1d,0x1f,0x1f,0x1f")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.recorded(), [0x1D, 0x1F, 0x0F, 0x1F])
        first_write = next(i for i, c in enumerate(calls) if c.startswith("-w"))
        self.assertEqual(sum(CC in c for c in calls[:first_write]), 4)
        # Read again now they are cleared: still the board's own.
        self.assertEqual(self.run_tool("stock", "--factory")[0], 0)
        self.assertEqual(self.recorded(), [0x1D, 0x1F, 0x0F, 0x1F])
        # And stock is that, not 0x07.
        code, out, calls = self.run_tool("stock")
        self.assertEqual((code, self.spi(calls)), (0, ["0x1d", "0x1f", "0xf", "0x1f"]), out)
        self.assertIn("36 of 40", out)

    def test_reading_writes_no_register(self):
        self.board(0x1D, 0x1F, 0x0F, 0x1F)
        code, out, calls = self.run_tool("0x1f,0x1f,0x1f,0x1f", "--factory")
        self.assertEqual(code, 0, out)
        self.assertEqual([c for c in calls if c.startswith("-w")], [])
        self.assertFalse(self.changed.exists())

    def test_stock_on_an_untouched_board_does_nothing(self):
        self.board(0x1D, 0x1F, 0x0F, 0x1F)
        for masks in ("stock", "0x07,0x07,0x07,0x07"):          # the second: what stock was written as
            for args in ([], ["--boot"]):
                self.assertEqual(self.run_tool(masks, *args)[::2], (0, []), (masks, args))

    def test_the_old_stock_never_turns_on_a_harvested_core(self):
        self.board(0x1D, 0x1F, 0x0F, 0x1F)
        self.run_tool("0x1f,0x1f,0x1f,0x1f")
        code, _, calls = self.run_tool("0x07,0x07,0x07,0x07")
        self.assertEqual((code, self.spi(calls)), (0, ["0x1d", "0x1f", "0xf", "0x1f"]))

    def test_start_up_skips_the_factorys_masks_and_applies_others(self):
        self.board(0x1D, 0x1F, 0x0F, 0x1F)
        self.run_tool("stock", "--factory")
        self.assertEqual(self.run_tool("0x1d,0x1f,0x0f,0x1f", "--boot")[::2], (0, []))
        code, _, calls = self.run_tool("0x1d,0x1f,0x1f,0x1f", "--boot")
        self.assertEqual((code, self.spi(calls)), (0, ["0x1d", "0x1f", "0x1f", "0x1f"]))

    def test_a_drive_moved_to_another_board(self):
        self.run_tool("stock", "--factory")
        self.assertEqual(self.recorded(), [7] * 4)
        self.board(0x1D, 0x0F, 0x0F, 0x1E)
        self.run_tool("stock", "--factory")
        self.assertEqual(self.recorded(), [0x1D, 0x0F, 0x0F, 0x1E])

    def test_nothing_harvested_is_no_reading(self):
        # Something else cleared the bits: neither recorded nor taken for stock.
        self.board(0x1F, 0x1F, 0x1F, 0x1F)
        code, out, _ = self.run_tool("stock", "--factory")
        self.assertEqual(code, 1)
        self.assertIn("off and on", out)
        self.assertFalse(self.factory.exists())
        self.board(0x07, 0x07, 0x07, 0x07)
        self.assertEqual(self.run_tool("stock", "--factory", UMR_FAIL_CC="1")[0], 1)
        self.assertFalse(self.factory.exists())
        self.changed.parent.mkdir(exist_ok=True)
        self.changed.touch()
        code, _, calls = self.run_tool("stock")                 # changed, and what to go back to is unknown
        self.assertEqual((code, self.spi(calls)), (1, []))

    def load(self):
        loader = importlib.machinery.SourceFileLoader("bc250_cu_apply", str(TOOL))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        mod = importlib.util.module_from_spec(spec)
        with mock.patch.object(sys, "dont_write_bytecode", True):
            loader.exec_module(mod)
        mod.FACTORY, mod.CHANGED = self.factory, self.changed
        return mod

    def info(self, *arrays, engines=2):
        """struct drm_amdgpu_info_device as the kernel fills it in."""
        bitmap = [0] * 16
        for at, cus in zip((0, 1, 4, 5), arrays, strict=True):
            bitmap[at] = cus
        return struct.pack("<8I2Q2I16I", *[0] * 5, engines, 2, *[0] * 5, *bitmap).ljust(1024, b"\0")

    def test_the_kernels_count_of_the_cores(self):
        mod = self.load()
        self.assertEqual(mod.masks_in(self.info(0x3F, 0x3F, 0x3F, 0x3F)), [7] * 4)       # a real board's answer
        self.assertEqual(mod.masks_in(self.info(0x3F3, 0x3FF, 0x0FF, 0x3FF)), [0x1D, 0x1F, 0x0F, 0x1F])
        self.assertIsNone(mod.masks_in(self.info(0xFF, 0, 0, 0, engines=1)))             # another GPU
        self.assertIsNone(mod.masks_in(self.info(0x3E, 0x3F, 0x3F, 0x3F)))               # half a WGP
        self.assertIsNone(mod.masks_in(self.info(0xFFF, 0x3F, 0x3F, 0x3F)))              # more than 5
        self.assertIsNone(mod.masks_in(bytes(1024)))

    def test_the_kernel_goes_before_the_registers_and_an_old_record(self):
        mod = self.load()
        umr = mock.Mock(dry=False)
        umr.read.return_value = 0x00FC0001                      # what umr read on that board
        with mock.patch.object(mod, "kernel_masks", return_value=None):
            self.assertEqual(mod.factory_masks(umr), [3] * 4)
        self.changed.parent.mkdir(exist_ok=True)
        self.changed.touch()                                    # all 40 on since the start
        with mock.patch.object(mod, "kernel_masks", return_value=[7] * 4):
            self.assertEqual(mod.factory_masks(umr), [7] * 4)
        self.assertEqual(self.recorded(), [7] * 4)
        with mock.patch.object(mod, "kernel_masks", return_value=[0x1F] * 4):
            self.assertEqual(mod.factory_masks(umr), [7] * 4)   # no reading: the record stands

    def test_masks(self):
        for bad in ("0x00,0x1f,0x1f,0x1f", "0x3f,0x1f,0x1f,0x1f", "0x20,0x1f,0x1f,0x1f", "0x1f,0x1f,0x1f",
                    "0x1f,0x1f,0x1f,0x1f,0x1f", "31,31,31,31", "", "$(reboot)"):
            code, _, calls = self.run_tool(bad)
            self.assertEqual(code, 2, bad)
            self.assertEqual(calls, [])
        for good in ("0x1d,0x1f,0x0f,0x1f", "0x01,0x10,0x03,0x1f"):
            self.assertEqual(self.run_tool(good)[0], 0, good)

    def test_lost_always_on_write_is_an_error(self):
        code, out, _ = self.run_tool("0x1f,0x1f,0x1f,0x1f", UMR_FAIL_RLC="1")
        self.assertEqual(code, 1)
        self.assertIn("power-gated", out)

    def test_falls_back_to_database_block_name(self):
        code, out, calls = self.run_tool("0x0f,0x0f,0x0f,0x0f", UMR_NO_1013="1")
        self.assertEqual(code, 0, out)
        self.assertTrue(all("gfx1010" in c for c in calls if c.startswith("-w")))


class Helper(unittest.TestCase):
    """mudos-helper writes the masks before the tool sees them: only good ones."""

    def test_masks_it_lets_through(self):
        text = (ROOT / "system/lib/mudos-helper").read_text()
        body = text[text.index("bc250-cu-apply:*)"):]
        check = "\n".join(line for line in body.split(";;")[0].splitlines() if "wgp" in line)
        self.assertIn("exit 2", check)
        for mask, ok in (("stock", True), ("0x1d,0x1f,0x0f,0x1f", True), ("0x1,0x1f,0x0f,0x10", True),
                         ("0x00,0x1f,0x1f,0x1f", False), ("0x20,0x1f,0x1f,0x1f", False), ("0x1f,0x1f,0x1f", False),
                         ("stock\nX=1", False), ("", False)):
            proc = subprocess.run(["bash", "-c", check, "helper"], env={**os.environ, "mask": mask}, check=False,
                                  capture_output=True)
            self.assertEqual(proc.returncode == 0, ok, mask)


class TrialCheck(unittest.TestCase):
    """The start after a test that hung: the cores before it, and which it was."""

    def rollback(self, trial):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "trial.json").write_text(json.dumps(trial))
            env = {**os.environ, "BC250_TRIAL_FILE": str(d / "trial.json"), "BC250_ETC": tmp, "BC250_STATE": str(d / "state")}
            subprocess.run([sys.executable, str(ROOT / "builds/bc250/bc250-trial-check")], env=env, check=True, capture_output=True)
            conf = (d / "bc250-cu-live-manager.conf").read_text().splitlines()[-1]
            return conf, json.loads((d / "state/bc250-rollback.json").read_text())

    def test_puts_back(self):
        conf, record = self.rollback({"kind": "cu-unlock", "rollback": {"mask": "stock"}, "trying": "0x1d,0x1f,0x1f,0x1f"})
        self.assertEqual(conf, "BC250_WGP_MASKS=stock")
        self.assertEqual(record["trying"], "0x1d,0x1f,0x1f,0x1f")
        conf, _ = self.rollback({"kind": "cu-unlock", "rollback": {"mask": "0x1d,0x1f,0x0f,0x1f"}})
        self.assertEqual(conf, "BC250_WGP_MASKS=0x1d,0x1f,0x0f,0x1f")

    def test_anything_else_is_stock(self):
        for mask in ("0x00,0x1f,0x1f,0x1f", "0x3f,0x1f,0x1f,0x1f", "stock\nX=1", 7, None):
            conf, record = self.rollback({"kind": "cu-unlock", "rollback": {"mask": mask}, "trying": "x\ny"})
            self.assertEqual(conf, "BC250_WGP_MASKS=stock", mask)
            self.assertNotIn("trying", record)
        self.assertEqual(self.rollback({"kind": "?"})[0], "BC250_WGP_MASKS=stock")


if __name__ == "__main__":
    unittest.main()
