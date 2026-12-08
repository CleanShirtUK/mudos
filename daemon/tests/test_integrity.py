"""Game files cut short are told apart from whole ones, by their own headers."""

import struct
import tempfile
import unittest
import zipfile
from pathlib import Path

from mudosd import integrity


def nsp(sizes: list[int]) -> bytes:
    """A PFS0 (NSP) header for files of these sizes, followed by their data."""
    names = b"".join(f"f{i}\0".encode() for i in range(len(sizes)))
    entries, offset = b"", 0
    for i, size in enumerate(sizes):
        entries += struct.pack("<QQII", offset, size, 0, 0)
        offset += size
    return b"PFS0" + struct.pack("<II", len(sizes), len(names)) + bytes(4) + entries + names + bytes(offset)


def iso(blocks: int) -> bytes:
    img = bytearray(2048 * blocks)
    pvd = bytearray(2048)
    pvd[0:6] = b"\x01CD001"
    pvd[80:84] = blocks.to_bytes(4, "little")
    pvd[128:130] = (2048).to_bytes(2, "little")
    img[16 * 2048:17 * 2048] = pvd
    return bytes(img)


class IntegrityTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def write(self, name: str, data: bytes) -> Path:
        path = self.tmp / name
        path.write_bytes(data)
        return path

    def test_whole_nsp_passes(self):
        self.assertIsNone(integrity.check_file(self.write("Game.nsp", nsp([5000, 70000]))))

    def test_cut_nsp_is_caught(self):
        data = nsp([5000, 70000])
        problem = integrity.check_file(self.write("Game.nsp", data[:len(data) // 3]))
        self.assertIn("incomplete", problem)

    def test_cut_iso_is_caught_and_whole_passes(self):
        self.assertIsNone(integrity.check_file(self.write("Disc.iso", iso(40))))
        self.assertIn("incomplete", integrity.check_file(self.write("Cut.iso", iso(40)[:2048 * 20])))

    def test_cut_zip_is_caught(self):
        path = self.tmp / "Game.zip"
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("game.sfc", bytes(100000))
        self.assertIsNone(integrity.check_file(path))
        path.write_bytes(path.read_bytes()[:500])
        self.assertIn("damaged", integrity.check_file(path))

    def test_unknown_formats_pass(self):
        self.assertIsNone(integrity.check_file(self.write("Game.sfc", bytes(1000))))
        self.assertIsNone(integrity.check_file(self.write("GameCube.iso", bytes(2048 * 20))))

    def test_expected_size_from_a_partial_read(self):
        """The server's copy is checked by reading only its header."""
        data = nsp([5000, 70000])

        class Head:
            def read_at(self, offset, size):
                return data[offset:offset + size]
        self.assertEqual(integrity.expected_size(Head(), "x.nsp"), len(data))


if __name__ == "__main__":
    unittest.main()
