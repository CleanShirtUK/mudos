import QtQuick
import Mudos

// First start: what the console is, every store's sign-in (once each, with
// Steam's two explained), then where everything lives. Every step can be
// skipped; System › Accounts has the same list later.
FocusScope {
    id: page
    property var shell
    property int step: 0

    function finish() {
        Backend.call("system.finishOnboarding", {})
        shell.pop()
    }

    Keys.onPressed: (event) => {
        if (Buttons.is(event, Buttons.b) && step > 0) { step--; event.accepted = true }
    }
    onStepChanged: Qt.callLater(() => (step === 1 ? accounts : buttons).forceActiveFocus())

    Backdrop { anchors.fill: parent }

    Column {
        id: column
        x: Theme.margin
        y: 120
        width: 1100
        spacing: 28
        Text {
            text: ["Welcome", "Your stores", "Ready to play"][page.step]
            color: Theme.text
            font.family: Theme.displayFont
            font.capitalization: Theme.displayCaps
            font.letterSpacing: Theme.displaySpacing
            font.pixelSize: Theme.textHero
            font.weight: Font.Bold
        }
        Text {
            width: parent.width
            wrapMode: Text.WordWrap
            lineHeight: 1.2
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textBody
            text: [
                "This console is run entirely with the controller. Your Steam, Epic Games and GOG "
                + "libraries, your RomM collection and ports sit side by side in one library; "
                + "games start straight from here, with no store launchers.",
                "Sign in to each store you use. It is asked once: the console stays signed in. "
                + "Steam asks twice, both once only: first for your library and downloads, then "
                + "for Valve's own Steam client, which some games refuse to start without. The "
                + "console keeps that client out of sight and starts it only for those games.",
                "Press Guide during a game for its menu: resume, go home, quit, or use the "
                + "controller as a mouse for a game's own menus. Add your own game files and "
                + "BIOS from your phone (System › Manage files from your phone) or a USB stick. Accounts can "
                + "be changed any time under System › Accounts."
            ][page.step]
        }
    }

    AccountsMenu {
        id: accounts
        visible: page.step === 1
        anchors { left: column.left; top: column.bottom; topMargin: 40 }
        width: 1000
        height: 520
        shell: page.shell
        dialogParent: page
        focus: page.step === 1
        Keys.onPressed: (event) => {
            // Start leaves the list for the last step.
            if (Buttons.is(event, Buttons.start)) { page.step = 2; event.accepted = true }
        }
    }

    MenuList {
        id: buttons
        anchors { right: parent.right; bottom: parent.bottom; rightMargin: Theme.margin; bottomMargin: 140 }
        width: 520
        visible: page.step !== 1
        focus: page.step !== 1
        items: page.step === 0
            ? [{ text: "Get started", action: () => page.step = 1 }]
            : [{ text: "Start playing", action: () => page.finish() }]
    }

    HintBar {
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin; bottomMargin: 56 }
        hints: page.step === 1
            ? [{ button: "a", text: "Sign in" }, { button: "start", text: "Continue" }, { button: "b", text: "Back" }]
            : page.step === 2 ? [{ button: "a", text: "Select" }, { button: "b", text: "Back" }]
                              : [{ button: "a", text: "Select" }]
    }
}
