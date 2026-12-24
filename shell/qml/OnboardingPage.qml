import QtQuick
import Mudos

// First start, a few quick steps: (1) welcome, and Wi-Fi if offline; the time
// zone, unless a seed set it (B23), and regional formats; (2) store
// accounts (each sign-in shows a code for the phone, and Y opens the phone
// companion for keys and logins); (3) frame generation, optional, skipped
// with one press; on a BC-250, guided tuning, the same; (last) ready, with
// the buttons worth knowing. Saves brought on a USB stick are set up silently.
// Accounts signed in on Mudos Desktop's USB creator (mudos-accounts.enc) wait
// for their 6-digit PIN in a step of their own, right after the welcome.
// Steam has a step of its own next: two codes in a row (its library, then
// Valve's client for DRM games), the client then finishing in the background.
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
                // Answered late, with the player already past it: back to it, or
                // the console would keep whatever time zone it started with.
                const at = page.ids.indexOf("time"), index = page.ids.indexOf(current)
                if (index >= 0) page.step = at >= 0 && index > at ? at : index
            }
        })
    }
    // Seeded accounts: their PIN step comes right after the welcome. The
    // first-boot service hands the stick's accounts to the console only after
    // the network is up, which can be after onboarding has asked (B26, UAT
    // 2026-12-22: no PIN step on a Steam Deck): until onboarding ends it keeps
    // asking, and accounts that arrive late get their PIN step at once, where
    // the player is, then onboarding goes on from there.
    property bool askPin: false
    property string pinAfter: "welcome"
    property bool seedChecked: false
    property var seedStatus: ({})
    function seedRows() {
        const accounts = (page.seedStatus.accounts || []).filter(a => a.id !== "settings")
        const rows = accounts.slice(0, accounts.length > 6 ? 5 : 6).map(a => ({ label: a.name, value: qsTr("On unlock") }))
        if (accounts.length > 6) rows.push({ label: qsTr("And more"), value: qsTr("%1 accounts").arg(Format.number(accounts.length - 5)) })
        if ((page.seedStatus.accounts || []).some(a => a.id === "settings"))
            rows.push({ label: qsTr("Settings"), value: qsTr("On unlock") })
        return rows
    }
    property var unlocked: null
    property int pinWait: 0
    function refreshSeed() {
        Backend.call("seed.status", {}, (r, e) => {
            if (e || !r) return
            page.seedStatus = r
            if (r.retryIn > 0) page.pinWait = r.retryIn
            if (!page.seedChecked && page.at === "welcome") {
                page.askPin = !!r.pendingAccounts   // right after this step
            } else if (!page.askPin && r.pendingAccounts) {
                // Arrived late: the PIN step goes in here, and is shown now.
                const at = page.step
                page.pinAfter = at > 0 ? page.ids[at - 1] : "welcome"
                page.askPin = true
                page.step = Math.max(0, page.ids.indexOf("pin"))
                Qt.callLater(() => pinEntry.forceActiveFocus())   // the same step number: no onStepChanged
            }
            page.seedChecked = true
        })
    }
    Timer {
        interval: 3000
        repeat: true
        running: !page.askPin && page.at !== "ready" && Backend.connected
        onTriggered: page.refreshSeed()
    }
    property bool unlocking: false
    function unlock(pin) {
        page.unlocking = true
        Backend.call("seed.unlockAccounts", { pin: pin }, (r, e) => {
            page.unlocking = false
            pinEntry.clear()
            if (e || !r) {
                pinEntry.message = e || qsTr("The accounts could not be unlocked.")
                pinEntry.messageBad = true
            } else if (r.ok) {
                page.unlocked = r
                const n = (r.applied || []).filter(a => a.indexOf(":") < 0 && !a.endsWith("-runtime")).length
                page.shell.toast(n === 1 ? qsTr("Signed in to 1 account") : qsTr("Signed in to %1 accounts").arg(Format.number(n)), "good")
                page.past("pin")
            } else {
                Sounds.play("pin-wrong")
                pinEntry.message = r.reason === "pin"
                    ? qsTr("That PIN does not match the one Mudos Desktop showed.")
                    : (r.message || qsTr("The accounts could not be unlocked."))
                pinEntry.messageBad = true
                if (r.retryIn > 0) page.pinWait = r.retryIn
            }
        })
    }
    // Steam, when this console has it: decided once, like the PIN step.
    property bool askSteam: false
    readonly property var steam: Backend.providers.find(x => x.id === "steam") || null
    function checkSteam() {
        if (page.askSteam || !page.steam || !page.steam.available) return
        const current = page.at
        page.askSteam = true
        const index = page.ids.indexOf(current)
        if (index >= 0) page.step = index
    }
    Connections { target: Backend; function onProvidersChanged() { page.checkSteam() } }
    readonly property bool steamAccount: !!(steam && steam.account)
    readonly property bool steamClient: !!(steam && steam.client && steam.client.signedIn)
    function openSteam(clientOnly) {
        page.shell.push(Qt.resolvedUrl("SignInPage.qml"), { shell: page.shell, provider: page.steam,
                        clientOnly: clientOnly, numbered: true, onSignedIn: () => { page.step++ } })
    }
    Timer {
        interval: 1000
        repeat: true
        running: page.pinWait > 0
        onTriggered: page.pinWait = Math.max(0, page.pinWait - 1)
    }
    readonly property var ids: {
        const base = ["welcome"].concat(askSteam ? ["steam"] : [])
                                .concat(askTime ? ["time"] : []).concat(["region", "accounts", "framegen"])
                                .concat(Ui.hardwareProfile === "bc250" ? ["bc250"] : []).concat(["ready"])
        if (!askPin) return base
        const after = Math.max(0, base.indexOf(pinAfter))
        return base.slice(0, after + 1).concat(["pin"]).concat(base.slice(after + 1))
    }
    readonly property string at: ids[step] || "ready"
    property var frameGen: ({})
    Component.onCompleted: { refreshFrameGen(); refreshTime(); refreshSeed(); checkSteam() }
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

    // On to the next step when what a step was waiting for is done, if the
    // player is still on it (Later or B may have been pressed meanwhile).
    function past(id) { if (page.at === id) page.step++ }

    property bool leaving: false
    readonly property bool finishing: leaving || Busy.on("setup-finish")
    function finish() {
        if (finishing) return
        const sh = shell
        const leave = err => {
            page.leaving = true
            if (err) sh.toast(err, "bad")
            // First setup only (not when setup is opened again from Settings):
            // the one-time library build, on its own screen. Asked before this
            // page goes, or Home would take presses until the answer.
            Backend.call("system.onboarding", {}, (o, e) => {
                sh.pop(page)
                if (!e && o && !o.libraryBuilt) sh.push(Qt.resolvedUrl("LibrarySetupPage.qml"), { shell: sh })
            })
        }
        Busy.run("setup-finish", qsTr("Finishing…"), "system.finishOnboarding", {}, () => leave(""), { failed: leave })
    }

    Keys.onPressed: (event) => {
        if (page.finishing) event.accepted = true
        else if (Buttons.is(event, Buttons.b) && step > 0) { Sounds.play("back"); step--; event.accepted = true }
        else if (Buttons.is(event, Buttons.start) && (at === "framegen" || at === "bc250" || at === "pin" || at === "steam")) { step++; event.accepted = true }   // skip
        else if (event.key === Buttons.y && at === "pin" && (page.unlocking || Busy.on("seed-discard"))) event.accepted = true
        else if (event.key === Buttons.y && at === "pin") {
            confirm.ask(qsTr("Sign in on the console instead?"),
                        qsTr("Without the PIN, the accounts on the USB stick can't be used. They are deleted from this console and you sign in to each store yourself."),
                        qsTr("Delete them"), () => Busy.run("seed-discard", qsTr("Deleting them…"), "seed.discardAccounts", {}, () => page.past("pin")))
            event.accepted = true
        }
        else if (event.key === Buttons.y && at === "accounts") {
            page.shell.push(Qt.resolvedUrl("CompanionPage.qml"), { shell: page.shell }); event.accepted = true
        }
    }
    onStepChanged: Qt.callLater(() => (at === "accounts" ? accounts : at === "pin" ? pinEntry : buttons).forceActiveFocus())
    // Back from guided tuning (done, or put off there): on to the next step.
    property bool bc250Opened: false
    onActiveFocusChanged: {
        if (activeFocus && at === "framegen") refreshFrameGen()
        if (activeFocus && at === "time") refreshTime()
        if (activeFocus && at === "bc250" && bc250Opened) { bc250Opened = false; step++ }
    }

    // The theme's page frame round it, as for every settings page (SubPage).
    readonly property string title: qsTr("Setup")
    readonly property var hints: at === "pin"
        ? [{ button: "a", text: qsTr("Type") }, { button: "x", text: qsTr("Delete") },
           { button: "y", text: qsTr("No PIN") }, { button: "start", text: qsTr("Later") }, { button: "b", text: qsTr("Back") }]
        : at === "accounts"
        ? [{ button: "a", text: qsTr("Select") }, { button: "y", text: qsTr("Use your phone") },
           { button: "start", text: qsTr("Continue") }, { button: "b", text: qsTr("Back") }]
        : at === "framegen" || at === "bc250" || at === "steam"
        ? [{ button: "a", text: qsTr("Select") }, { button: "start", text: qsTr("Skip") }, { button: "b", text: qsTr("Back") }]
        : [{ button: "a", text: qsTr("Select") }].concat(step > 0 ? [{ button: "b", text: qsTr("Back") }] : [])
    readonly property var shownHints: hints   // what the frame shows (as SubPage's)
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
        // P16: a row for each account the stick carries (six at most: more
        // would run into the hint bar), and how many more.
        pin: { title: qsTr("From your USB stick"),
          about: qsTr("Unlocking signs the console in to:"),
          facts: page.seedRows(),
          note: qsTr("Mudos Desktop showed this PIN when it made the USB stick.") },
        steam: { title: qsTr("Two Steam Guard approvals"),
          facts: [
              { label: qsTr("Code 1 of 2"), value: page.steamAccount ? qsTr("Approved") : qsTr("Library and downloads"),
                tone: page.steamAccount ? "good" : "" },
              { label: qsTr("Code 2 of 2"),
                value: page.steamClient ? (page.steam.client.settingUp ? qsTr("Approved, setting up in the background") : qsTr("Approved"))
                                        : qsTr("Background runtime for DRM games"),
                tone: page.steamClient ? "good" : "" },
          ],
          note: qsTr("Scan both with the Steam app on your phone (Steam Guard). Games without DRM need only the first.") },
        welcome: { title: qsTr("Library and Store"),
          about: qsTr("Sign in to the stores you use, then install your owned games from Available. Browse Store for new games.") },
        framegen: { title: qsTr("Frame generation (optional)"),
          facts: [
              { label: qsTr("Status"), value: page.frameGen.available ? qsTr("Ready") : (page.frameGen.reason || qsTr("Needs Lossless Scaling")),
                tone: page.frameGen.available ? "good" : "" },
              { label: qsTr("Turned on"), value: qsTr("Per game, from its page") },
          ],
          note: qsTr("You can set this up later in Tools › Frame generation.") },
        time: { title: qsTr("Time zone settings"),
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
              { label: qsTr("Your own files"), value: qsTr("Tools › Files from phone or computer") },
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
        Backing { target: column; padding: 28 }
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
                text: ({ welcome: qsTr("Welcome"), pin: qsTr("Unlock your accounts"), steam: qsTr("Steam"), time: qsTr("Time zone"), region: qsTr("Language and region"),
                         accounts: qsTr("Your accounts"), framegen: qsTr("Frame generation"),
                         bc250: qsTr("BC-250 tuning"), ready: qsTr("Ready to play") })[page.at]
                color: Theme.text
                font.family: Theme.displayFont
                font.capitalization: Theme.displayCaps
                font.letterSpacing: Theme.displaySpacing
                font.pixelSize: Theme.textHero
                font.weight: Font.Bold
                width: parent.width
                fontSizeMode: Text.HorizontalFit
                minimumPixelSize: Theme.textLarge
            }
            Text {
                width: parent.width
                wrapMode: Text.WordWrap
                lineHeight: 1.2
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textBody
                text: ({
                    welcome: Boot.online ? qsTr("Set up your console with your controller.") : qsTr("Connect to Wi-Fi to access your online accounts, or continue with offline setup."),
                    pin: qsTr("Enter the 6-digit PIN Mudos Desktop showed when it made this USB stick. The console then signs in to your accounts by itself."),
                    steam: qsTr("To play Steam games that use DRM, Mudos needs two independent Steam Guard approvals: one for your library and downloads, and one for Valve's background runtime. You'll scan two codes in a row, and setup will finish in the background."),
                    time: qsTr("Choose the time zone for the clock on Home, in saves and in games."),
                    region: qsTr("Choose how the console shows dates, times, numbers and temperatures."),
                    accounts: page.unlocked
                        ? qsTr("Your accounts from Mudos Desktop are signed in. Sign in to any other store you use here.")
                        : qsTr("Sign in to each store you use. Most sign-ins show a code to scan with your phone. Press Y to use your phone for keys and other logins."),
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
            shell: page.shell
            dialogParent: page
            deferRuntimes: true
            focus: page.at === "accounts"
            Keys.onPressed: (event) => {
                // Start leaves the list for the next step.
                if (Buttons.is(event, Buttons.start)) { page.step++; event.accepted = true }
            }
        }

        PinEntry {
            id: pinEntry
            anchors { left: column.left; top: column.bottom; topMargin: 48 }
            visible: page.at === "pin"
            focus: page.at === "pin"
            busy: page.unlocking || page.pinWait > 0 || Busy.on("seed-discard")
            busyText: page.pinWait > 0 ? qsTr("Too many tries. Try again in %1 seconds.").arg(Format.number(page.pinWait))
                                       : Busy.text("seed-discard") || qsTr("Unlocking…")
            onSubmitted: (pin) => page.unlock(pin)
        }

        MenuList {
            id: buttons
            anchors { left: column.left; top: column.bottom; topMargin: 48 }
            width: 520
            visible: page.at !== "accounts" && page.at !== "pin"
            focus: page.at !== "accounts" && page.at !== "pin"
            items: page.at === "welcome"
                ? (!Boot.online
                    ? [{ text: qsTr("Connect to Wi-Fi"), detail: qsTr("Offline"), action: () => page.shell.push(Qt.resolvedUrl("NetworkPage.qml"), { shell: page.shell }) },
                       { text: qsTr("Get started"), action: () => page.step = 1 }]
                    : [{ text: qsTr("Get started"), action: () => page.step = 1 }])
                : page.at === "steam"
                ? (page.steamAccount && page.steamClient
                    ? [{ text: qsTr("Continue"), detail: qsTr("Ready"), action: () => page.step++ }]
                    : page.steamAccount
                    ? [{ text: qsTr("Scan code 2 of 2"), detail: qsTr("DRM runtime"), action: () => page.openSteam(true) },
                       { text: qsTr("Skip DRM runtime for now"), detail: qsTr("Later"), action: () => page.step++ }]
                    : [{ text: qsTr("Scan the two codes"), detail: qsTr("Code 1 of 2 first"), action: () => page.openSteam(false) },
                       { text: qsTr("Skip Steam for now"), detail: qsTr("Optional"), action: () => page.step++ }])
                : page.at === "time"
                ? (page.tz.chosen
                    ? [{ text: qsTr("Continue"), detail: page.zoneLabel(page.tz.zone), action: () => page.step++ },
                       { text: qsTr("Choose another"), action: () => page.openZones() }]
                    : page.tz.suggested
                    ? [{ text: qsTr("Use %1").arg(page.zoneLabel(page.tz.suggested)), detail: qsTr("Suggested"),
                         busy: Busy.text("timezone"),
                         action: () => Busy.run("timezone", qsTr("Setting the time zone…"), "system.setTimezone", { zone: page.tz.suggested },
                                                () => { page.refreshTime(); page.past("time") }) },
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
                   { text: page.frameGen.available ? qsTr("Frame generation settings") : qsTr("Set up Lossless Scaling"),
                     detail: page.frameGen.available ? qsTr("Ready") : qsTr("Install"),
                     action: () => page.shell.push(Qt.resolvedUrl("FrameGenPage.qml"), { shell: page.shell }) }]
                : page.at === "bc250"
                ? [{ text: qsTr("Skip for now"), detail: qsTr("Optional"), action: () => page.step++ },
                   { text: qsTr("Tune my BC-250"), detail: qsTr("About 15 min"),
                     action: () => { page.bc250Opened = true
                                     page.shell.push(Qt.resolvedUrl("Bc250GuidePage.qml"), { shell: page.shell, fromSetup: true }) } }]
                : [{ text: qsTr("Start playing"), busy: page.finishing ? qsTr("Finishing…") : "", action: () => page.finish() }]
        }

        DetailPanel {
            anchors { left: column.right; leftMargin: 48; right: parent.right; top: column.top }
            // Never past the area: the Ready to play list ran into the hint bar.
            maxHeight: parent.height
            height: Math.min(implicitHeight, parent.height)
            detail: page.at === "accounts" ? (accounts.currentPanel || {}) : page.panels[page.at]
        }
    }
    ConfirmDialog { id: confirm; parent: page; anchors.fill: parent; returnFocus: pinEntry }
}
