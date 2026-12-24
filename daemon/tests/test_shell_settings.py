"""The shell's settings pages, read as text: slips that leave a setting out of
reach without any error."""
import re
import unittest
from pathlib import Path

QML = Path(__file__).resolve().parents[2] / "shell" / "qml"


class SystemMenu(unittest.TestCase):
    def test_every_setting_is_in_one_section(self):
        # "Language and region" was in no section: Liquid and Blades never showed it.
        text = (QML / "SystemTab.qml").read_text()
        items, sections = text.split("readonly property var sections:", 1)
        ids = re.findall(r'\{ id: "(\w+)"', items.split("readonly property var items:", 1)[1])
        listed = re.findall(r'"(\w+)"', " ".join(re.findall(r"rows\(\[(.*?)\]\)", sections)))
        self.assertGreater(len(ids), 15)
        self.assertEqual(sorted(ids), sorted(listed))


class NoController(unittest.TestCase):
    def test_reads_what_the_daemon_answers(self):
        # Without Bluetooth the daemon answers {active: false, error}; the
        # screen looked for `available` and said it was still searching.
        text = (QML / "NoControllerOverlay.qml").read_text()
        self.assertIn("r.active !== false", text)
        self.assertNotIn("r.available", text)


    def test_says_that_pairing_failed(self):
        for page in ("NoControllerOverlay", "ControllersPage"):
            self.assertIn('"bluetooth.pairFailed"', (QML / f"{page}.qml").read_text(), page)

    def test_no_bluetooth_ends_the_search(self):
        text = (QML / "ControllersPage.qml").read_text()
        failed = text.split('"system.bluetoothAutoPair", { active: on }', 1)[1].split("page.shell.toast", 1)[0]
        self.assertIn('page.pairingText = ""', failed)

    def test_a_failed_first_answer_is_shown(self):
        # Time zone and About ignored an error: an empty list, or blank facts.
        for page in ("TimeZonePage", "AboutPage"):
            text = (QML / f"{page}.qml").read_text()
            self.assertIn("page.answered(", text, page)
            self.assertIn("onRetry:", text, page)

    def test_setup_steps_start_on_their_first_row(self):
        # "Skip for now" (the second row) left the second row selected on the
        # next step too.
        text = (QML / "OnboardingPage.qml").read_text()
        self.assertIn("onStepChanged: Qt.callLater(() => { buttons.currentIndex = 0;", text)

    def test_setup_promises_no_number_of_steps(self):
        # "Step 3 of 6", then "Step 3 of 5": steps join while setup is open.
        text = (QML / "OnboardingPage.qml").read_text()
        self.assertIn('qsTr("Step %1")', text)
        self.assertNotIn("Step %1 of", text)

    def test_accounts_says_why_no_stores_are_listed(self):
        # A failed library.providers left Accounts with only RetroAchievements
        # and the chat apps, and no reason.
        text = (QML / "AccountsMenu.qml").read_text()
        self.assertIn("subtitle: Backend.providersError", text)
        self.assertIn("Backend.retryProviders()", text)
        backend = (QML.parent / "src" / "backend.cpp").read_text()
        self.assertIn("setProvidersError(err)", backend)
        self.assertIn("setProvidersError({})", backend)


class Erasing(unittest.TestCase):
    def test_reinstall_needs_the_installer_that_asks(self):
        # With only recovery-installed, mudos-reset erased at once, after the
        # shell had promised another question in the installer.
        boot = (QML.parent / "src" / "boot.cpp").read_text()
        has = boot.split("bool Boot::hasInstaller() const {", 1)[1].split("}", 1)[0]
        self.assertIn("recovery-installed", has)
        self.assertIn("recovery-boot-safe", has)
        self.assertIn('Boot::reinstall() { helper("mudos-reset:reinstall"); }', boot)
        for page in ("ResetPage", "RecoveryMenu"):
            text = (QML / f"{page}.qml").read_text()
            asked = text.split('qsTr("Restart into the installer?")', 1)[1].split("Erase everything", 1)[0]
            self.assertIn("Boot.reinstall()", asked, page)
            self.assertNotIn("Boot.factoryRestore()", asked, page)

    def test_recovery_starts_on_no(self):
        text = (QML / "RecoveryMenu.qml").read_text()
        for name in ("twicePage", "confirmPage"):
            body = text.split(f"function {name}(", 1)[1].split("items: [", 1)[1]
            self.assertTrue(body.lstrip().startswith('{ text: qsTr("No")'), name)


class SidePanels(unittest.TestCase):
    def test_a_panel_is_as_tall_as_what_it_says(self):
        # Two facts in a panel as tall as the list beside it: mostly empty.
        for page in ("AccountsPage", "StreamingPage", "UpdatesPage", "Bc250TuningPage", "ControllersPage"):
            self.assertNotIn("asideMinHeight", (QML / f"{page}.qml").read_text(), page)
        self.assertNotIn("implicitHeight, menu.contentHeight", (QML / "SystemTab.qml").read_text())


if __name__ == "__main__":
    unittest.main()
