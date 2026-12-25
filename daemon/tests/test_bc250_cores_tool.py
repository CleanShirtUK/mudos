"""bc250-cores (builds/bc250): the spare CPU cores' firmware variable and boot
entry, against a fake efivars file and fake efibootmgr."""
import importlib.machinery
import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TOOL = Path(__file__).resolve().parents[2] / "builds/bc250/bc250-cores"


def load():
    loader = importlib.machinery.SourceFileLoader("bc250_cores", str(TOOL))
    spec = importlib.util.spec_from_loader("bc250_cores", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


BOOT = """BootCurrent: 0008
Timeout: 1 seconds
BootOrder: 0008,0007,0002,0000,0001
Boot0000* Limine\tVenHw(99e275e7-75a0-4b37-a2e6-c5385e6c00cb)
Boot0001* CoreUnlock\tVenHw(99e275e7-75a0-4b37-a2e6-c5385e6c00cb)
Boot0007* Limine\tHD(1,GPT,7cec0d79,0x800,0x800000)/\\EFI\\LIMINE\\LIMINE_X64.EFI
Boot0008* UEFI OS\tHD(1,GPT,7cec0d79,0x800,0x800000)/\\EFI\\BOOT\\BOOTX64.EFI
"""


class FakeFirmware:
    def __init__(self, text):
        self.text, self.calls = text, []

    def __call__(self, *args):
        self.calls.append(args)
        if args[:1] == ("--create",):
            self.text = self.text.replace("BootOrder: ", "BootOrder: 0009,") + \
                "Boot0009* Mudos core unlock\tHD(1,GPT,x)/\\EFI\\mudos\\coreunlock.efi\n"
        elif args[:1] == ("-o",):
            lines = self.text.splitlines()
            self.text = "\n".join(f"BootOrder: {args[1]}" if l.startswith("BootOrder") else l for l in lines) + "\n"
        elif args[-1:] == ("-B",):
            self.text = "\n".join(l for l in self.text.splitlines() if not l.startswith(f"Boot{args[1]}")) + "\n"
        return self.text


class CoresTool(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.mod = load()
        self.mod.VAR = self.tmp / "MudosCoreUnlock-x"
        self.mod.ESP = self.tmp / "boot"
        self.mod.SOURCE = self.tmp / "mudos-coreunlock.efi"
        self.mod.SOURCE.write_bytes(b"MZ efi")
        self.fw = FakeFirmware(BOOT)
        self.mod.efibootmgr = self.fw
        self.mod.esp_disk = lambda: ("/dev/nvme90n1", "1")
        ioctl = mock.patch.object(self.mod.fcntl, "ioctl", lambda f, req, arg: b"\0\0\0\0")
        ioctl.start()
        self.addCleanup(ioctl.stop)

    def run_cmd(self, cmd, cpus=12):
        with mock.patch.object(self.mod.os, "cpu_count", lambda: cpus):
            return self.mod.main(["bc250-cores", cmd])

    def test_variable_layout(self):
        self.mod.write_var(2, 1, 0x77)
        self.assertEqual(self.mod.VAR.read_bytes(), b"\x07\0\0\0\x02\x01\x77")
        self.assertEqual(self.mod.read_var(), (2, 1, 0x77))

    def test_trial_installs_first_and_drops_the_toolkit_entry(self):
        self.run_cmd("trial")
        self.assertEqual((self.mod.ESP / "EFI/mudos/coreunlock.efi").read_bytes(), b"MZ efi")
        self.assertIn(("-b", "0001", "-B"), self.fw.calls)                     # stale CoreUnlock
        order, labels = self.mod.entries()
        self.assertEqual(labels[order[0]], "Mudos core unlock")
        self.assertEqual(self.mod.read_var()[:2], (1, 0))

    def test_pin_puts_it_back_in_front(self):
        self.run_cmd("trial")
        self.fw("-o", "0008,0009,0007")                                        # a bootloader update
        self.run_cmd("pin")
        self.assertEqual(self.mod.entries()[0][0], "0009")

    def test_confirm(self):
        self.mod.write_var(2, 1, 0x77)
        self.run_cmd("confirm", cpus=16)
        self.assertEqual(self.mod.read_var()[1], 0)                            # 8 cores: confirmed
        self.mod.write_var(2, 1, 0x77)
        self.run_cmd("confirm", cpus=12)
        self.assertEqual(self.mod.read_var()[1], 4)                            # pending, but 6: failed
        self.mod.write_var(2, 2, 0x77)
        self.run_cmd("confirm", cpus=12)
        self.assertEqual(self.mod.read_var()[1], 2)                            # fell back: left for the player

    def test_keep_retry_stock(self):
        self.assertEqual(self.run_cmd("keep"), 1)                              # nothing on: nothing to keep
        self.mod.write_var(1, 0, 0x77)
        self.run_cmd("keep")
        self.assertEqual(self.mod.read_var()[:2], (2, 0))
        self.mod.write_var(2, 2, 0x77)
        self.run_cmd("retry")
        self.assertEqual(self.mod.read_var()[:2], (2, 0))
        self.run_cmd("stock")
        self.assertEqual(self.mod.read_var()[:2], (0, 0))

    def test_unknown_command(self):
        with mock.patch("sys.stderr"):
            self.assertEqual(self.run_cmd("remove-everything"), 2)


if __name__ == "__main__":
    unittest.main()
