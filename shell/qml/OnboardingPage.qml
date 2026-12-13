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
    property var homeSaves: ({})
    property var frameGen: ({})
    Component.onCompleted: { refreshSaves(); refreshFrameGen() }
    function refreshSaves() { Backend.call("saves.homeStatus", {}, (r, err) => { if (!err) page.homeSaves = r }) }
    function refreshFrameGen() { Backend.call("framegen.status", {}, (r, err) => { if (!err && r) page.frameGen = r }) }
    Connections {
        target: Backend
        function onNotification(method, params) { if (method === "saves.homeChanged") page.homeSaves = params }
    }

    function finish() {
        Backend.call("system.finishOnboarding", {})
        shell.pop()
    }

    Keys.onPressed: (event) => {
        if (Buttons.is(event, Buttons.b) && step > 0) { step--; event.accepted = true }
    }
    onStepChanged: Qt.callLater(() => (step === 1 ? accounts : step === 2 ? streaming : buttons).forceActiveFocus())
    onActiveFocusChanged: {
        if (activeFocus && step === 3) refreshFrameGen()
        if (activeFocus && step === 4) refreshSaves()
    }

    // The theme's page frame round it, as for every settings page (SubPage).
    readonly property string title: "Setup"
    readonly property var hints: step === 1 || step === 2
        ? [{ button: "a", text: "Select" }, { button: "start", text: "Continue" }, { button: "b", text: "Back" }]
        : step >= 3 ? [{ button: "a", text: "Select" }, { button: "b", text: "Back" }]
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
              { label: "Free games", value: "Hundreds, from Flathub" },
              { label: "Controls", value: "Only the controller, always" },
          ],
          note: "Every game starts from this screen. No store launcher ever opens." },
        null,   // the selected store, from the accounts list
        null,   // streaming, from its list
        { title: "Frame generation",
          facts: [
              { label: "Status", value: page.frameGen.available ? "Ready" : (page.frameGen.reason || "Needs Lossless Scaling"),
                tone: page.frameGen.available ? "good" : "warn" },
              { label: "Default", value: page.frameGen.settings && page.frameGen.settings.enabled
                                         ? (page.frameGen.settings.multiplier || 2) + "× on" : "Per-game" },
          ],
          note: "Smoother motion in most games: Windows games, native versions and emulators alike. It needs Lossless Scaling from Steam." },
        { title: "Your saves",
          facts: [
              { label: "Steam games", value: "Steam Cloud" },
              { label: "Epic and GOG games", value: "Their store's cloud" },
              { label: "Emulated games", value: "RomM" },
              { label: "Everything else", value: page.homeSaves.on ? "Your home server · on" : "Your home server, if set up",
                tone: page.homeSaves.on ? "good" : "" },
          ],
          note: "Saves come down before you play and go up after. Nothing is overwritten without a copy kept aside." },
        { title: "Good to know",
          facts: [
              { label: "Guide during a game", value: "Resume, quick settings, quit" },
              { label: "Guide at Home", value: "Quick settings" },
              { label: "Hold Guide", value: page.shell && page.shell.canSuspend ? "Sleep, restart, power off" : "Restart, power off" },
              { label: "Your own files", value: "Tools › Files from your phone" },
              { label: "Wi-Fi & Network", value: "System › Network & Wi-Fi" },
              { label: "Accounts later", value: "System › Accounts" },
              { label: "Streaming later", value: "System › Streaming" },
              { label: "Saves later", value: "System › Saves" },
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
                text: "Step " + (page.step + 1) + " of 6"
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                font.weight: Font.DemiBold
            }
            Text {
                text: ["Welcome", "Your accounts", "Other screens", "Frame generation", "Your saves", "Ready to play"][page.step]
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
                    + "libraries, your RomM collection and native versions of classics sit side by side in one library; "
                    + "games start straight from here, with no store launchers.",
                    "Sign in to each store you use, plus RetroAchievements and Discord — once each. "
                    + "Steam asks twice, also once only: for your library and downloads, then for Valve's "
                    + "own Steam client, which some games need. The console keeps it out of sight.",
                    "Play the console on a phone, tablet, TV or computer at home with the free "
                    + "Moonlight app. Turn streaming on to let your devices find it, then pair each "
                    + "one once with the PIN it shows. You can skip this and do it later.",
                    "Lossless Scaling makes motion smoother by drawing extra frames between the ones a "
                    + "game draws (2×, 3× or 4×), in most games. If you own Lossless Scaling on Steam, you can "
                    + "install it right here or configure it anytime later in Tools › Frame generation.",
                    "Most saves follow you by themselves, through each store's cloud and RomM. Some Epic "
                    + "and GOG games have no cloud saves: those can back up to a computer at home with "
                    + "Ludusavi. All it needs is SSH on that computer and your password there, once.",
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
            visible: page.step === 0 || page.step >= 3
            focus: page.step === 0 || page.step >= 3
            items: page.step === 0
                ? (!Boot.online
                    ? [{ text: "Connect to Wi-Fi", detail: "Offline", action: () => page.shell.push(Qt.resolvedUrl("NetworkPage.qml"), { shell: page.shell }) },
                       { text: "Get started", action: () => page.step = 1 }]
                    : [{ text: "Get started", action: () => page.step = 1 }])
                : page.step === 3
                ? [{ text: page.frameGen.available ? "Configure Frame generation" : "Set up Lossless Scaling",
                     detail: page.frameGen.available ? "Ready" : "Install",
                     action: () => page.shell.push(Qt.resolvedUrl("FrameGenPage.qml"), { shell: page.shell }) },
                   { text: page.frameGen.available ? "Continue" : "Skip for now", action: () => page.step = 4 }]
                : page.step === 4
                ? [{ text: page.homeSaves.on ? "Backing up to " + page.homeSaves.host : "Back up to my home server",
                     detail: page.homeSaves.on ? "Change" : "",
                     action: () => page.shell.push(Qt.resolvedUrl("HomeSavesPage.qml"), { shell: page.shell, fromSetup: true }) },
                   { text: page.homeSaves.on ? "Continue" : "Not now", action: () => page.step = 5 }]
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
