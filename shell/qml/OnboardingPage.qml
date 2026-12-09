import QtQuick
import Mudos

// First start: what the console is, every store's sign-in (once each, with
// Steam's two explained), streaming to other screens, then where everything
// lives. Every step can be skipped; System › Accounts and System › Streaming
// have the same lists later.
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
    onStepChanged: Qt.callLater(() => (step === 1 ? accounts : step === 2 ? streaming : buttons).forceActiveFocus())

    // The theme's page frame round it, as for every settings page (SubPage).
    readonly property string title: "Setup"
    readonly property var hints: step === 1 || step === 2
        ? [{ button: "a", text: "Select" }, { button: "start", text: "Continue" }, { button: "b", text: "Back" }]
        : step === 3 ? [{ button: "a", text: "Select" }, { button: "b", text: "Back" }]
                     : [{ button: "a", text: "Select" }]
    readonly property rect area: frame.item ? frame.item.area : Qt.rect(Theme.margin, 120, width - 2 * Theme.margin, height - 280)
    layer.enabled: Theme.pixelate > 1
    layer.smooth: false
    layer.textureSize: Qt.size(width / Theme.pixelate, height / Theme.pixelate)
    Loader {
        id: frame
        anchors.fill: parent
        source: Theme.part("Frame")
        onLoaded: item.page = page
    }

    readonly property var panels: [
        { title: "What is here",
          facts: [
              { label: "Stores", value: "Steam, Epic Games, GOG" },
              { label: "Your collection", value: "RomM, played in its emulators" },
              { label: "Ports and recompilations", value: "Native PC versions of classics" },
              { label: "Controls", value: "Only the controller, always" },
          ],
          note: "Every game starts from this screen. No store launcher ever opens." },
        null,   // the selected store, from the accounts list
        null,   // streaming, from its list
        { title: "Good to know",
          facts: [
              { label: "Guide during a game", value: "Resume, home, quit" },
              { label: "Hold Guide", value: "Sleep, restart, power off" },
              { label: "Your own files", value: "Tools › Files from your phone" },
              { label: "Accounts later", value: "System › Accounts" },
              { label: "Streaming later", value: "System › Streaming" },
          ],
          note: "Saves stay with the console when a game is uninstalled." },
    ]

    FocusScope {
        id: body
        focus: true
        x: page.area.x
        y: page.area.y
        width: page.area.width
        height: page.area.height
        Column {
            id: column
            width: Theme.hubListWidth
            spacing: 28
            Text {
                text: "Step " + (page.step + 1) + " of 4"
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                font.weight: Font.DemiBold
            }
            Text {
                text: ["Welcome", "Your stores", "Other screens", "Ready to play"][page.step]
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
                    "Sign in to each store you use, once: the console stays signed in. Steam asks "
                    + "twice, also once only: for your library and downloads, then for Valve's own "
                    + "Steam client, which some games need. The console keeps it out of sight.",
                    "Play the console on a phone, tablet, TV or computer at home with the free "
                    + "Moonlight app. Turn streaming on to let your devices find it, then pair each "
                    + "one once with the PIN it shows. You can skip this and do it later.",
                    "Everything is set. Your library fills in as each store answers, and game "
                    + "artwork and details follow by themselves."
                ][page.step]
            }
        }

        AccountsMenu {
            id: accounts
            visible: page.step === 1
            anchors { left: column.left; top: column.bottom; topMargin: 40 }
            width: Theme.hubListWidth
            height: parent.height - y
            clip: true
            shell: page.shell
            dialogParent: page
            focus: page.step === 1
            Keys.onPressed: (event) => {
                // Start leaves the list for the last step.
                if (Buttons.is(event, Buttons.start)) { page.step = 2; event.accepted = true }
            }
        }

        StreamingMenu {
            id: streaming
            visible: page.step === 2
            anchors { left: column.left; top: column.bottom; topMargin: 40 }
            width: Theme.hubListWidth
            height: parent.height - y
            clip: true
            shell: page.shell
            dialogParent: page
            focus: page.step === 2
            Keys.onPressed: (event) => {
                if (Buttons.is(event, Buttons.start)) { page.step = 3; event.accepted = true }
            }
        }

        MenuList {
            id: buttons
            anchors { left: column.left; top: column.bottom; topMargin: 48 }
            width: 520
            visible: page.step === 0 || page.step === 3
            focus: page.step === 0 || page.step === 3
            items: page.step === 0
                ? [{ text: "Get started", action: () => page.step = 1 }]
                : [{ text: "Start playing", action: () => page.finish() }]
        }

        DetailPanel {
            anchors { left: column.right; leftMargin: 48; right: parent.right; top: column.top }
            height: implicitHeight
            detail: page.step === 1 ? (accounts.currentPanel || {})
                  : page.step === 2 ? (streaming.currentPanel || {}) : page.panels[page.step]
        }
    }
}
