"""bc250-cu-apply against a stand-in umr: the writes it makes, and when it refuses."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "builds/bc250/bc250-cu-apply"

FAKE_UMR = """#!/usr/bin/env bash
echo "$*" >> "$UMR_LOG"
case "$*" in
  -r*gfx1013*) [[ -n "$UMR_NO_1013" ]] && { echo "[ERROR]: unknown asic block"; exit 1; }; echo "0x00000007" ;;
  -r*) echo "0x00000007" ;;
  *mmRLC_PG_ALWAYS_ON_WGP_MASK*) [[ -n "$UMR_FAIL_RLC" ]] && echo "[ERROR]: write failed" ;;
esac
exit 0
"""


class CuApply(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        (self.d / "bin").mkdir()
        umr = self.d / "bin" / "umr"
        umr.write_text(FAKE_UMR)
        umr.chmod(0o755)
        self.conf = self.d / "cu.conf"
        self.log = self.d / "umr.log"

    def run_tool(self, masks, *args, **env):
        self.conf.write_text(f"# x\nBC250_WGP_MASKS={masks}\n")
        self.log.write_text("")
        full = {**os.environ, "PATH": f"{self.d / 'bin'}:{os.environ['PATH']}", "BC250_CU_CONF": str(self.conf),
                "UMR_LOG": str(self.log), **env}
        full.pop("UMR_ASIC", None)
        proc = subprocess.run([sys.executable, str(TOOL), *args], env=full, capture_output=True, text=True)
        return proc.returncode, proc.stdout, self.log.read_text().splitlines()

    def test_unlock_all(self):
        code, out, calls = self.run_tool("0x1f,0x1f,0x1f,0x1f")
        self.assertEqual(code, 0, out)
        self.assertIn("40 of 40", out)
        writes = [c for c in calls if c.startswith("-w")]
        self.assertEqual(len(writes), 1 + 4 * 2 + 1)
        self.assertEqual(writes[-1], "-w cyan_skillfish.gfx1013.mmRLC_PG_ALWAYS_ON_WGP_MASK 0x1f")
        self.assertIn("-w cyan_skillfish.gfx1013.mmSPI_PG_ENABLE_STATIC_WGP_MASK 0x1f -b 1 1 0xffffffff", writes)

    def test_boot_leaves_stock_alone_but_reset_writes(self):
        code, out, calls = self.run_tool("0x07,0x07,0x07,0x07", "--boot")
        self.assertEqual((code, calls), (0, []))
        code, out, calls = self.run_tool("0x07,0x07,0x07,0x07")       # back to stock, live
        self.assertEqual(code, 0)
        self.assertIn("-w cyan_skillfish.gfx1013.mmRLC_PG_ALWAYS_ON_WGP_MASK 0x7", calls)

    def test_rejects_bad_masks(self):
        for bad in ("0x03,0x1f,0x1f,0x1f", "0x3f,0x1f,0x1f,0x1f", "0x1f,0x1f,0x1f", "$(reboot)"):
            code, _, calls = self.run_tool(bad)
            self.assertEqual(code, 2, bad)
            self.assertEqual(calls, [])

    def test_lost_always_on_write_is_an_error(self):
        code, out, _ = self.run_tool("0x1f,0x1f,0x1f,0x1f", UMR_FAIL_RLC="1")
        self.assertEqual(code, 1)
        self.assertIn("power-gated", out)

    def test_falls_back_to_database_block_name(self):
        code, out, calls = self.run_tool("0x0f,0x0f,0x0f,0x0f", UMR_NO_1013="1")
        self.assertEqual(code, 0, out)
        self.assertTrue(all("gfx1010" in c for c in calls if c.startswith("-w")))


if __name__ == "__main__":
    unittest.main()
