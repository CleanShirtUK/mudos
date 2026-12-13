import QtQuick
import Mudos

// First start, four quick steps: (1) welcome, and Wi-Fi if offline; (2) store
// accounts (each sign-in shows a code for the phone, and Y opens the phone
// companion for keys and logins); (3) frame generation, optional, skipped
// with one press; (4) ready, with the buttons worth knowing. Streaming and
// home-server saves are explained the first time their pages open; saves
// brought on a USB stick are set up silently.
FocusScope {
    id: page
    property var shell
    property int step: 0
    property var frameGen: ({})
    Component.onCompleted: refreshFrameGen()
    function refreshFrameGen() { Backend.call("framegen.status", {}, (r, err) => { if (!err && r) page.frameGen = r }) }

    function finish() {
        Backend.call("system.finishOnboarding", {})
        shell.pop()
    }

    Keys.onPressed: (event) => {
        if (Buttons.is(event, Buttons.b) && step > 0) { step--; event.accepted = true }
        else if (Buttons.is(event, Buttons.start) && step === 2) { step = 3; event.accepted = true }   // skip
        else if (event.key === Buttons.y && step === 1) {
            page.shell.push(Qt.resolvedUrl("CompanionPage.qml"), { shell: page.shell }); event.accepted = true
        }
    }
    onStepChanged: Qt.callLater(() => (step === 1 ? accounts : buttons).forceActiveFocus())
    onActiveFocusChanged: if (activeFocus && step === 2) refreshFrameGen()

    // The theme's page frame round it, as for every settings page (SubPage).
    readonly property string title: "Setup"
    readonly property var hints: step === 1
        ? [{ button: "a", text: "Select" }, { button: "y", text: "Use your phone" }, { button: "start", text: "Continue" }, { button: "b", text: "Back" }]
        : step === 2 ? [{ button: "a", text: "Select" }, { button: "start", text: "Skip" }, { button: "b", text: "Back" }]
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
              { label: "Network", value: Boot.online ? "Online" : "Offline: connect first", tone: Boot.online ? "good" : "warn" },
              { label: "Stores", value: "Steam, Epic Games, GOG" },
              { label: "Your collection", value: "RomM, played in its emulators" },
              { label: "Free games", value: "Hundreds, from Flathub" },
              { label: "Controls", value: "Only the controller, always" },
          ],
          note: "Every game starts from this screen. No store launcher ever opens." },
        null,   // the selected store, from the accounts list
        { title: "Frame generation (optional)",
          facts: [
              { label: "Status", value: page.frameGen.available ? "Ready" : (page.frameGen.reason || "Needs Lossless Scaling"),
                tone: page.frameGen.available ? "good" : "" },
              { label: "Default", value: page.frameGen.settings && page.frameGen.settings.enabled
                                         ? (page.frameGen.settings.multiplier || 2) + "× on" : "Per-game" },
          ],
          note: "Skip it if unsure: Tools › Frame generation has it anytime." },
        { title: "Good to know",
          facts: [
              { label: "Guide during a game", value: "Resume, quick settings, quit" },
              { label: "Guide at Home", value: "Quick settings" },
              { label: "Hold Guide", value: page.shell && page.shell.canSuspend ? "Sleep, restart, power off" : "Restart, power off" },
              { label: "Library", value: "Installed: play now" },
              { label: "Available", value: "Install in one press" },
              { label: "Store", value: "Find new games" },
              { label: "Your own files", value: "Tools › Files from your phone" },
              { label: "Saves", value: "Follow you, through the clouds" },
              { label: "Later", value: "System: accounts, Wi-Fi, streaming, saves" },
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
                text: ["Welcome", "Your accounts", "Frame generation", "Ready to play"][page.step]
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
                    (Boot.online ? "" : "First, connect to Wi-Fi. ")
                    + "This console is run entirely with the controller. Your Steam, Epic Games and GOG "
                    + "libraries, your RomM collection and native versions of classics sit side by side in one library; "
                    + "games start straight from here, with no store launchers.",
                    "Sign in to each store you use, once each. Most sign-ins show a code to scan with your phone, "
                    + "so you type passwords there, not with the controller. Keys and other logins can come "
                    + "from your phone too (Y). Skip any you do not use.",
                    "Optional. Lossless Scaling makes motion smoother by drawing extra frames between the ones a "
                    + "game draws (2×, 3× or 4×). If you own it on Steam, set it up here; or skip, and find it later "
                    + "in Tools › Frame generation.",
                    "Everything is set. Your library fills in as each store answers, and game "
                    + "artwork follows by itself."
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
                // Start leaves the list for the next step.
                if (Buttons.is(event, Buttons.start)) { page.step = 2; event.accepted = true }
            }
        }

        MenuList {
            id: buttons
            anchors { left: column.left; top: column.bottom; topMargin: 48 }
            width: 520
            visible: page.step !== 1
            focus: page.step !== 1
            items: page.step === 0
                ? (!Boot.online
                    ? [{ text: "Connect to Wi-Fi", detail: "Offline", action: () => page.shell.push(Qt.resolvedUrl("NetworkPage.qml"), { shell: page.shell }) },
                       { text: "Get started", action: () => page.step = 1 }]
                    : [{ text: "Get started", action: () => page.step = 1 }])
                : page.step === 2
                ? [{ text: "Skip for now", detail: "Optional", action: () => page.step = 3 },
                   { text: page.frameGen.available ? "Turn on frame generation" : "Set up Lossless Scaling",
                     detail: page.frameGen.available ? "Ready" : "Install",
                     action: () => page.shell.push(Qt.resolvedUrl("FrameGenPage.qml"), { shell: page.shell }) }]
                : [{ text: "Start playing", action: () => page.finish() }]
        }

        DetailPanel {
            anchors { left: column.right; leftMargin: 48; right: parent.right; top: column.top }
            height: implicitHeight
            detail: page.step === 1 ? (accounts.currentPanel || {}) : page.panels[page.step]
        }
    }
}
