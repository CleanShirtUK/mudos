import QtQuick
import Mudos

// First start, a few quick steps: (1) welcome, and Wi-Fi if offline; the time
// zone, unless a seed set it (B23); (2) store
// accounts (each sign-in shows a code for the phone, and Y opens the phone
// companion for keys and logins); (3) frame generation, optional, skipped
// with one press; on a BC-250, guided tuning, the same; (last) ready, with
// the buttons worth knowing. Streaming and
// home-server saves are explained the first time their pages open; saves
// brought on a USB stick are set up silently.
FocusScope {
    id: page
    property var shell
    property int step: 0
    // The steps, by name: a BC-250 has one more (guided tuning).
    // The time zone step is decided once, at the start: choosing one must not
    // take the step away from under the player.
    property bool askTime: false
    property var tz: ({})
    function refreshTime() {
        Backend.call("system.timezone", {}, (r, e) => {
            if (e || !r) return
            const first = !page.tz.zones
            page.tz = r
            if (first) page.askTime = !r.chosen
        })
    }
    readonly property var ids: ["welcome"].concat(askTime ? ["time"] : []).concat(["accounts", "framegen"])
                               .concat(Ui.hardwareProfile === "bc250" ? ["bc250"] : []).concat(["ready"])
    readonly property string at: ids[step] || "ready"
    property var frameGen: ({})
    Component.onCompleted: { refreshFrameGen(); refreshTime() }
    function zoneLabel(id) {
        const z = (page.tz.zones || []).find(x => x.id === id)
        return z ? (z.region === "Other" ? z.city : z.city + ", " + z.region) : ""
    }
    function refreshFrameGen() { Backend.call("framegen.status", {}, (r, err) => { if (!err && r) page.frameGen = r }) }

    function openZones() {
        page.shell.push(Qt.resolvedUrl("TimeZonePage.qml"), { shell: page.shell,
                        onChosen: () => { page.refreshTime(); page.step++ } })
    }

    function finish() {
        const sh = shell
        Backend.call("system.finishOnboarding", {}, (r, err) => {
            sh.pop(page)
            // First setup only (not when setup is opened again from Settings):
            // the one-time library build, on its own screen.
            Backend.call("system.onboarding", {}, (o, e) => {
                if (!e && o && !o.libraryBuilt) sh.push(Qt.resolvedUrl("LibrarySetupPage.qml"), { shell: sh })
            })
        })
    }

    Keys.onPressed: (event) => {
        if (Buttons.is(event, Buttons.b) && step > 0) { step--; event.accepted = true }
        else if (Buttons.is(event, Buttons.start) && (at === "framegen" || at === "bc250")) { step++; event.accepted = true }   // skip
        else if (event.key === Buttons.y && at === "accounts") {
            page.shell.push(Qt.resolvedUrl("CompanionPage.qml"), { shell: page.shell }); event.accepted = true
        }
    }
    onStepChanged: Qt.callLater(() => (at === "accounts" ? accounts : buttons).forceActiveFocus())
    // Back from guided tuning (done, or put off there): on to the next step.
    property bool bc250Opened: false
    onActiveFocusChanged: {
        if (activeFocus && at === "framegen") refreshFrameGen()
        if (activeFocus && at === "time") refreshTime()
        if (activeFocus && at === "bc250" && bc250Opened) { bc250Opened = false; step++ }
    }

    // The theme's page frame round it, as for every settings page (SubPage).
    readonly property string title: "Setup"
    readonly property var hints: at === "accounts"
        ? [{ button: "a", text: "Select" }, { button: "y", text: "Use your phone" }, { button: "start", text: "Continue" }, { button: "b", text: "Back" }]
        : at === "framegen" || at === "bc250" ? [{ button: "a", text: "Select" }, { button: "start", text: "Skip" }, { button: "b", text: "Back" }]
        : at === "ready" ? [{ button: "a", text: "Select" }, { button: "b", text: "Back" }]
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

    readonly property var panels: ({
        welcome: { title: "What is here",
          facts: [
              { label: "Network", value: Boot.online ? "Online" : "Offline: connect first", tone: Boot.online ? "good" : "warn" },
              { label: "Stores", value: "Steam, Epic Games, GOG" },
              { label: "Your collection", value: "RomM, played in its emulators" },
              { label: "Free games", value: "Hundreds, from Flathub" },
              { label: "Controls", value: "Only the controller, always" },
          ],
          note: "Every game starts from this screen. No store launcher ever opens." },
        framegen: { title: "Frame generation (optional)",
          facts: [
              { label: "Status", value: page.frameGen.available ? "Ready" : (page.frameGen.reason || "Needs Lossless Scaling"),
                tone: page.frameGen.available ? "good" : "" },
              { label: "Default", value: page.frameGen.settings && page.frameGen.settings.enabled
                                         ? (page.frameGen.settings.multiplier || 2) + "× on" : "Per-game" },
          ],
          note: "Skip it if unsure: Tools › Frame generation has it anytime." },
        time: { title: "Time zone",
          facts: [
              { label: "Now", value: page.tz.zone && page.tz.chosen ? page.zoneLabel(page.tz.zone) : "Not set (UTC)",
                tone: page.tz.chosen ? "good" : "" },
              { label: "Suggested", value: page.tz.suggested ? page.zoneLabel(page.tz.suggested) : "Choose yours" },
          ],
          note: "Change it any time in System › Time zone." },
        bc250: { title: "BC-250 tuning (optional)",
          facts: [
              { label: "What it does", value: "More graphics cores, faster speeds" },
              { label: "How", value: "Each step tested under load" },
              { label: "Takes", value: "About 15 minutes" },
          ],
          note: "Skip it if unsure: System › BC-250 Hardware › Guided tuning has it anytime." },
        ready: { title: "Good to know",
          facts: [
              { label: "Guide during a game", value: "Resume, quick settings, quit" },
              { label: "Guide at Home", value: "Quick settings" },
              { label: "Hold Guide", value: page.shell && page.shell.canSuspend ? "Sleep, restart, power off" : "Restart, power off" },
              { label: "Guide + right stick", value: "A pointer in a game, A clicks" },
              { label: "Library", value: "Installed: play now" },
              { label: "Available", value: "Install in one press" },
              { label: "Store", value: "Find new games" },
              { label: "Your own files", value: "Tools › Files from your phone" },
              { label: "Saves", value: "Follow you, through the clouds" },
              { label: "Later", value: "System: accounts, Wi-Fi, streaming, saves" },
          ],
          note: "Saves stay with the console when a game is uninstalled." },
    })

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
                text: "Step " + (page.step + 1) + " of " + page.ids.length
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                font.weight: Font.DemiBold
            }
            Text {
                text: ({ welcome: "Welcome", time: "Time zone", accounts: "Your accounts", framegen: "Frame generation",
                         bc250: "BC-250 tuning", ready: "Ready to play" })[page.at]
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
                text: ({
                    welcome: (Boot.online ? "" : "First, connect to Wi-Fi. ")
                    + "This console is run entirely with the controller. Your Steam, Epic Games and GOG "
                    + "libraries, your RomM collection and native versions of classics sit side by side in one library; "
                    + "games start straight from here, with no store launchers.",
                    time: "Where are you? The console's clock follows your time zone: the time on Home, "
                    + "in saves and in games.",
                    accounts: "Sign in to each store you use, once each. Most sign-ins show a code to scan with your phone, "
                    + "so you type passwords there, not with the controller. Keys and other logins can come "
                    + "from your phone too (Y). Skip any you do not use.",
                    framegen: "Optional. Lossless Scaling makes motion smoother by drawing extra frames between the ones a "
                    + "game draws (2×, 3× or 4×). If you own it on Steam, set it up here; or skip, and find it later "
                    + "in Tools › Frame generation.",
                    bc250: "Optional. Your BC-250 can run more graphics cores and faster than it ships with. "
                    + "Guided tuning finds how far yours safely goes, testing each step and keeping only what passes. "
                    + "Skip it, and find it later in System › BC-250 Hardware.",
                    ready: "Everything is set. Your library fills in as each store answers, and game "
                    + "artwork follows by itself."
                })[page.at]
            }
        }

        AccountsMenu {
            id: accounts
            visible: page.at === "accounts"
            anchors { left: column.left; top: column.bottom; topMargin: 40 }
            width: Theme.hubListWidth
            height: parent.height - y
            clip: true
            shell: page.shell
            dialogParent: page
            focus: page.at === "accounts"
            Keys.onPressed: (event) => {
                // Start leaves the list for the next step.
                if (Buttons.is(event, Buttons.start)) { page.step++; event.accepted = true }
            }
        }

        MenuList {
            id: buttons
            anchors { left: column.left; top: column.bottom; topMargin: 48 }
            width: 520
            visible: page.at !== "accounts"
            focus: page.at !== "accounts"
            items: page.at === "welcome"
                ? (!Boot.online
                    ? [{ text: "Connect to Wi-Fi", detail: "Offline", action: () => page.shell.push(Qt.resolvedUrl("NetworkPage.qml"), { shell: page.shell }) },
                       { text: "Get started", action: () => page.step = 1 }]
                    : [{ text: "Get started", action: () => page.step = 1 }])
                : page.at === "time"
                ? (page.tz.chosen
                    ? [{ text: "Continue", detail: page.zoneLabel(page.tz.zone), action: () => page.step++ },
                       { text: "Choose another", action: () => page.openZones() }]
                    : page.tz.suggested
                    ? [{ text: "Use " + page.zoneLabel(page.tz.suggested), detail: "Suggested",
                         action: () => Backend.call("system.setTimezone", { zone: page.tz.suggested }, (r, e) => {
                             if (e) { page.shell.toast(e, "bad"); return }
                             page.refreshTime(); page.step++ }) },
                       { text: "Choose another", action: () => page.openZones() }]
                    : [{ text: "Choose your time zone", action: () => page.openZones() }])
                : page.at === "framegen"
                ? [{ text: "Skip for now", detail: "Optional", action: () => page.step++ },
                   { text: page.frameGen.available ? "Turn on frame generation" : "Set up Lossless Scaling",
                     detail: page.frameGen.available ? "Ready" : "Install",
                     action: () => page.shell.push(Qt.resolvedUrl("FrameGenPage.qml"), { shell: page.shell }) }]
                : page.at === "bc250"
                ? [{ text: "Skip for now", detail: "Optional", action: () => page.step++ },
                   { text: "Tune my BC-250", detail: "About 15 min",
                     action: () => { page.bc250Opened = true
                                     page.shell.push(Qt.resolvedUrl("Bc250GuidePage.qml"), { shell: page.shell, fromSetup: true }) } }]
                : [{ text: "Start playing", action: () => page.finish() }]
        }

        DetailPanel {
            anchors { left: column.right; leftMargin: 48; right: parent.right; top: column.top }
            height: implicitHeight
            detail: page.at === "accounts" ? (accounts.currentPanel || {}) : page.panels[page.at]
        }
    }
}
