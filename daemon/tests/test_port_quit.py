"""Amnesia's port is ended at once on Quit (it ignores every close request)."""
import unittest

from mudosd import recipes


class PortQuitTest(unittest.TestCase):
    def test_amnesia_recipe_quits_at_once(self):
        adapters = recipes.load_port_adapters()
        amnesia = adapters["amnesia-the-dark-descent-amnesia-the-dark-descent-redux"]
        self.assertEqual(amnesia["quit"], "at_once")

    def test_other_ports_keep_the_grace(self):
        for slug, adapter in recipes.load_port_adapters().items():
            if "amnesia" not in slug:
                self.assertEqual(adapter["quit"], "", slug)


if __name__ == "__main__":
    unittest.main()
