"""The MangoHud layer branch comes from the app's runtime metadata."""
import unittest

from mudosd.flatpak_layers import vulkan_layer_branch

KDE = """[Runtime]
name=org.kde.Platform

[Extension org.freedesktop.Platform.VulkanLayer]
version = 25.08
directory = lib/extensions/vulkan
subdirectories = true
no-autodownload = true
merge-dirs = share/vulkan/implicit_layer.d;share/vulkan/explicit_layer.d;
"""


class BranchTest(unittest.TestCase):
    def test_kde_runtime_asks_for_its_base(self):
        self.assertEqual(vulkan_layer_branch(KDE), "25.08")

    def test_no_spaces(self):
        self.assertEqual(vulkan_layer_branch(KDE.replace(" = ", "=")), "25.08")

    def test_no_extension_point(self):
        self.assertEqual(vulkan_layer_branch("[Runtime]\nname=x\n"), "")

    def test_garbage(self):
        self.assertEqual(vulkan_layer_branch("not ini"), "")


if __name__ == "__main__":
    unittest.main()
