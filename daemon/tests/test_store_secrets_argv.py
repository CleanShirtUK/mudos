"""P2-7: a store sign-in code never goes on a command line where the CLI
can take it another way (legendary reads it from its prompt on stdin)."""

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mudosd.providers import epic


class EpicCodeOnStdin(unittest.TestCase):
    def test_code_is_typed_into_legendarys_prompt(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            record = root / "record.json"
            fake = root / "legendary"
            fake.write_text(f"""#!{sys.executable}
import json, os, sys
code = sys.stdin.readline().strip() if sys.argv[1] == "auth" else ""
with open({str(record)!r}, "a") as f:
    f.write(json.dumps({{"argv": sys.argv[1:], "stdin": code, "browser": os.environ.get("BROWSER")}}) + "\\n")
""")
            fake.chmod(0o755)
            prov = epic.EpicProvider.__new__(epic.EpicProvider)
            prov._exe_override = str(fake)
            prov._account = (epic.NEVER, None)
            prov._env = dict

            async def account():
                return {"displayName": "x"}

            with mock.patch.object(prov, "account", account):
                asyncio.run(prov.sign_in_complete('{"authorizationCode": "abcdef0123456789abcdef"}'))
            calls = [json.loads(line) for line in record.read_text().splitlines()]
            self.assertEqual(calls[0]["argv"], ["auth", "--disable-webview"])
            self.assertEqual(calls[0]["stdin"], "abcdef0123456789abcdef")
            self.assertEqual(calls[0]["browser"], "true")
            self.assertNotIn("abcdef0123456789abcdef", json.dumps(calls[0]["argv"]))


if __name__ == "__main__":
    unittest.main()
