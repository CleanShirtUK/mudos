import QtQuick
import Mudos

// First start, a few quick steps: (1) welcome, and Wi-Fi if offline; the time
// zone, unless a seed set it (B23), and regional formats; (2) store
// accounts (each sign-in shows a code for the phone, and Y opens the phone
// companion for keys and logins); (3) frame generation, optional, skipped
// with one press; on a BC-250, guided tuning, the same; (last) ready, with
// the buttons worth knowing. Saves brought on a USB stick are set up silently.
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
            if (first) {
                const current = page.at
                page.askTime = !r.chosen
                const index = page.ids.indexOf(current)
                if (index >= 0) page.step = index
            }
        })
    }
    readonly property var ids: ["welcome"].concat(askTime ? ["time"] : []).concat(["region", "accounts", "framegen"])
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
    function openRegional() {
        page.shell.push(Qt.resolvedUrl("RegionalPage.qml"), { shell: page.shell,
                        view: "formats", onChosen: () => { page.step++ } })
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
    readonly property string title: qsTr("Setup")
    readonly property var hints: at === "accounts"
        ? [{ button: "a", text: qsTr("Select") }, { button: "y", text: qsTr("Use your phone") },
           { button: "start", text: qsTr("Continue") }, { button: "b", text: qsTr("Back") }]
        : at === "framegen" || at === "bc250"
        ? [{ button: "a", text: qsTr("Select") }, { button: "start", text: qsTr("Skip") }, { button: "b", text: qsTr("Back") }]
        : [{ button: "a", text: qsTr("Select") }].concat(step > 0 ? [{ button: "b", text: qsTr("Back") }] : [])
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
        welcome: { title: qsTr("What is here"),
          facts: [
              { label: qsTr("Network"), value: Boot.online ? qsTr("Online") : qsTr("Offline. Connect first."), tone: Boot.online ? "good" : "warn" },
              { label: qsTr("Stores"), value: "Steam, Epic Games, GOG" },
              { label: qsTr("Your collection"), value: qsTr("RomM, played in its emulators") },
              { label: qsTr("Free games"), value: qsTr("Hundreds, from Flathub") },
              { label: qsTr("Controls"), value: qsTr("Only the controller, always") },
          ],
          note: qsTr("Every game starts from this screen.") },
        framegen: { title: qsTr("Frame generation (optional)"),
          facts: [
              { label: qsTr("Status"), value: page.frameGen.available ? qsTr("Ready") : (page.frameGen.reason || qsTr("Needs Lossless Scaling")),
                tone: page.frameGen.available ? "good" : "" },
              { label: qsTr("Default"), value: page.frameGen.settings && page.frameGen.settings.enabled
                                         ? qsTr("%1× on").arg(Format.number(page.frameGen.settings.multiplier || 2)) : qsTr("Per-game") },
          ],
          note: qsTr("You can set this up later in Tools › Frame generation.") },
        time: { title: qsTr("Time zone"),
          facts: [
              { label: qsTr("Now"), value: page.tz.zone && page.tz.chosen ? page.zoneLabel(page.tz.zone) : qsTr("Not set (UTC)"),
                tone: page.tz.chosen ? "good" : "" },
              { label: qsTr("Suggested"), value: page.tz.suggested ? page.zoneLabel(page.tz.suggested) : qsTr("Choose yours") },
          ],
          note: qsTr("Change it any time in System › Time zone.") },
        region: { title: qsTr("Regional formats"),
          facts: [
              { label: qsTr("Current"), value: Regional.formatId ? Regional.formatLabel : qsTr("System default") },
          ] },
        bc250: { title: qsTr("BC-250 tuning (optional)"),
          facts: [
              { label: qsTr("What it does"), value: qsTr("More graphics cores, faster speeds") },
              { label: qsTr("How"), value: qsTr("Each step tested under load") },
              { label: qsTr("Takes"), value: qsTr("About 15 minutes") },
          ],
          note: qsTr("You can run it later in System › BC-250 Hardware › Guided tuning.") },
        ready: { title: qsTr("Good to know"),
          facts: [
              { label: qsTr("Guide during a game"), value: qsTr("Resume, quick settings, quit") },
              { label: qsTr("Guide at Home"), value: qsTr("Quick settings") },
              { label: qsTr("Hold Guide"), value: page.shell && page.shell.canSuspend ? qsTr("Sleep, restart, power off") : qsTr("Restart, power off") },
              { label: qsTr("Guide + right stick"), value: qsTr("Move the pointer in a game. Press A to click.") },
              { label: qsTr("Library"), value: qsTr("Play your installed games") },
              { label: qsTr("Available"), value: qsTr("Install in one press") },
              { label: qsTr("Store"), value: qsTr("Find new games") },
              { label: qsTr("Your own files"), value: qsTr("Tools › Files from your phone") },
              { label: qsTr("Saves"), value: qsTr("Follow you through the cloud") },
              { label: qsTr("Later"), value: qsTr("Accounts, Wi-Fi, streaming and saves are in System") },
          ],
          note: qsTr("Saves stay with the console when a game is uninstalled.") },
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
                text: qsTr("Step %1 of %2").arg(Format.number(page.step + 1)).arg(Format.number(page.ids.length))
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                font.weight: Font.DemiBold
            }
            Text {
                text: ({ welcome: qsTr("Welcome"), time: qsTr("Time zone"), region: qsTr("Language and region"),
                         accounts: qsTr("Your accounts"), framegen: qsTr("Frame generation"),
                         bc250: qsTr("BC-250 tuning"), ready: qsTr("Ready to play") })[page.at]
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
                    welcome: (Boot.online ? "" : qsTr("First, connect to Wi-Fi.") + " ")
                    + qsTr("Control the console with your gamepad. Play games from Steam, Epic Games, GOG, your RomM collection and native ports from one library."),
                    time: qsTr("Choose the time zone for the clock on Home, in saves and in games."),
                    region: qsTr("Choose how the console shows dates, times, numbers and temperatures."),
                    accounts: qsTr("Sign in to each store you use. Most sign-ins show a code to scan with your phone. Press Y to use your phone for keys and other logins."),
                    framegen: qsTr("Lossless Scaling makes motion smoother by drawing extra frames. If you own it on Steam, set it up here or later in Tools › Frame generation."),
                    bc250: qsTr("Guided tuning tests higher speeds and more graphics cores on your BC-250. You can run it here or later in System › BC-250 Hardware."),
                    ready: qsTr("Your library fills in as each store answers, and game artwork follows automatically.")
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
                    ? [{ text: qsTr("Connect to Wi-Fi"), detail: qsTr("Offline"), action: () => page.shell.push(Qt.resolvedUrl("NetworkPage.qml"), { shell: page.shell }) },
                       { text: qsTr("Get started"), action: () => page.step = 1 }]
                    : [{ text: qsTr("Get started"), action: () => page.step = 1 }])
                : page.at === "time"
                ? (page.tz.chosen
                    ? [{ text: qsTr("Continue"), detail: page.zoneLabel(page.tz.zone), action: () => page.step++ },
                       { text: qsTr("Choose another"), action: () => page.openZones() }]
                    : page.tz.suggested
                    ? [{ text: qsTr("Use %1").arg(page.zoneLabel(page.tz.suggested)), detail: qsTr("Suggested"),
                         action: () => Backend.call("system.setTimezone", { zone: page.tz.suggested }, (r, e) => {
                             if (e) { page.shell.toast(e, "bad"); return }
                             page.refreshTime(); page.step++ }) },
                       { text: qsTr("Choose another"), action: () => page.openZones() }]
                    : [{ text: qsTr("Choose your time zone"), action: () => page.openZones() }])
                : page.at === "region"
                ? [{ text: qsTr("Continue"), action: () => page.step++ },
                   { text: qsTr("Choose regional formats"), action: () => page.openRegional() }]
                    .concat(Regional.languages.length > 1 ? [{
                        text: qsTr("Choose language"),
                        action: () => page.shell.push(Qt.resolvedUrl("RegionalPage.qml"), { shell: page.shell, view: "language" })
                    }] : [])
                : page.at === "framegen"
                ? [{ text: qsTr("Skip for now"), detail: qsTr("Optional"), action: () => page.step++ },
                   { text: page.frameGen.available ? qsTr("Turn on frame generation") : qsTr("Set up Lossless Scaling"),
                     detail: page.frameGen.available ? qsTr("Ready") : qsTr("Install"),
                     action: () => page.shell.push(Qt.resolvedUrl("FrameGenPage.qml"), { shell: page.shell }) }]
                : page.at === "bc250"
                ? [{ text: qsTr("Skip for now"), detail: qsTr("Optional"), action: () => page.step++ },
                   { text: qsTr("Tune my BC-250"), detail: qsTr("About 15 min"),
                     action: () => { page.bc250Opened = true
                                     page.shell.push(Qt.resolvedUrl("Bc250GuidePage.qml"), { shell: page.shell, fromSetup: true }) } }]
                : [{ text: qsTr("Start playing"), action: () => page.finish() }]
        }

        DetailPanel {
            anchors { left: column.right; leftMargin: 48; right: parent.right; top: column.top }
            height: implicitHeight
            detail: page.at === "accounts" ? (accounts.currentPanel || {}) : page.panels[page.at]
        }
    }
}
