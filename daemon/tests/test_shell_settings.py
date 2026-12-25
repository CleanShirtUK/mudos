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
        failed = text.split('"system.bluetoothAutoPair", { active: on, owner: "page" }', 1)[1].split("page.shell.toast", 1)[0]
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
        self.assertIn("onAtChanged: Qt.callLater(page.showStep)", text)
        self.assertIn("buttons.currentIndex = 0", text.split("function showStep()", 1)[1].split("\n    }", 1)[0])

    def test_a_step_that_changes_under_a_sign_in(self):
        # A PIN step that came late was skipped by Steam's "signed in" (step++),
        # and took the controller from the sign-in page.
        text = (QML / "OnboardingPage.qml").read_text()
        for name in ("onSignedIn", "onChosen"):
            for body in text.split(name + ": ")[1:]:
                self.assertNotIn("step++", body.split("\n", 1)[0], name)
        self.assertFalse(".forceActiveFocus" in text)

    def test_setup_stays_when_it_could_not_finish(self):
        # finishOnboarding starts the library build: leaving anyway opened a
        # page that waited for a build that never started.
        text = (QML / "OnboardingPage.qml").read_text()
        self.assertIn("{ failed: err => { page.finishError = err", text)

    def test_library_setup_has_a_way_out_after_a_failure(self):
        text = (QML / "LibrarySetupPage.qml").read_text()
        self.assertIn('page.failed = e ? String(e)', text)
        self.assertIn('setup.state === "waiting"', text)
        self.assertIn("if (Backend.connected) page.ask()", text)
        keys = text.split("Keys.onPressed", 1)[1].split("Backdrop", 1)[0]
        self.assertIn("page.canLeave &&", keys)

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
        self.assertIn('Boot::reinstall() { reset("reinstall"); }', boot)
        self.assertIn('Boot::factoryRestore() { reset("erase"); }', boot)
        self.assertNotIn("mudos-reset:factory", boot)
        for page in ("ResetPage", "RecoveryMenu"):
            text = (QML / f"{page}.qml").read_text()
            asked = text.split('qsTr("Restart into the installer?")', 1)[1].split("Erase everything", 1)[0]
            self.assertIn("Boot.reinstall()", asked, page)
            self.assertNotIn("Boot.factoryRestore()", asked, page)

    def test_a_reset_that_did_not_happen_is_said(self):
        # mudos-reset refuses (exit 3) without an installer that can be used.
        text = (QML / "ResetFailure.qml").read_text()
        self.assertIn("code === 3", text)
        for page in ("ResetPage", "RecoveryMenu"):
            self.assertIn("ResetFailure {", (QML / f"{page}.qml").read_text(), page)

    def test_system_says_what_it_could_not_read(self):
        # A failed read showed "UTC", "Off" or "Not set up" as if it were so.
        text = (QML / "SystemTab.qml").read_text()
        for name in ("network", "perf", "streaming", "storage", "runners", "saves", "updates", "timezone", "remote", "artwork"):
            self.assertIn(f'read("{name}", ', text)
            self.assertIn(f"failed.{name} ? unread", text)

    def test_updates_never_says_up_to_date_after_a_failed_check(self):
        text = (QML / "UpdatesPage.qml").read_text()
        for at in text.split('qsTr("Up to date")')[:-1]:
            self.assertIn("page.status.error ?", at[-260:])

    def test_old_controls_of_the_player_are_listed(self):
        text = (QML / "ControllersPage.qml").read_text()
        self.assertIn('!(p.builtin && p.mode === "gamepad")', text)

    def test_late_answers_are_not_for_a_newer_question(self):
        for page, check in (("PairingDialog", "mine === root.opening"), ("SignInPage", "mine !== page.attempt"),
                            ("DiscordSignInPage", "mine !== page.attempt"), ("RunnersPage", "mine !== page.lookup"),
                            ("LibrarySetupPage", "mine !== page.question")):
            self.assertIn(check, (QML / f"{page}.qml").read_text(), page)
        done = (QML / "SignInPage.qml").read_text().split("function done(", 1)[1].split("\n    }", 1)[0]
        self.assertLess(done.index("if (!here) return"), done.index("next()"))

    def test_no_property_takes_an_anchor_line_name(self):
        # Item's own are FINAL: a page with `property bool left` doesn't load.
        import re
        for path in QML.rglob("*.qml"):
            clash = re.findall(r"^\s*(?:readonly |required )*property \w+ (left|right|top|bottom|baseline|horizontalCenter|verticalCenter)\b",
                               path.read_text(), re.MULTILINE)
            self.assertEqual(clash, [], path.name)

    def test_storage_erases_only_the_drive_it_asked_about(self):
        # Drives swapped while the question was open: both can be sdzzb, and the
        # new one was erased.
        text = (QML / "StoragePage.qml").read_text()
        run = text.split('"storage.format", {', 1)
        self.assertIn("id: page.formatId(d), total: d.total", run[1].split("}", 1)[0])
        self.assertIn("if (!page.drives.some(x => page.same(x, d)))", run[0].rsplit('qsTr("Erase the drive")', 1)[1])
        self.assertIn("confirm.close()", text.split("onDrivesChanged:", 1)[1].split("function gone", 1)[0])
        self.assertIn("page.whichDrive(d)", run[0].rsplit("confirm.ask(", 1)[1])

    def test_a_saved_key_shows_its_fingerprint(self):
        # The daemon gives a saved key's fingerprint as its id.
        text = (QML / "RemoteAccessPage.qml").read_text()
        self.assertNotIn("key.fingerprint", text)
        self.assertIn("arg(k.id)", text)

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
