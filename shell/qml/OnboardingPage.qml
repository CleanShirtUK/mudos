import QtQuick
import Mudos

// First start, a few quick steps: (1) welcome, and Wi-Fi if offline; the time
// zone, unless a seed set it (B23), and regional formats; (2) store
// accounts (each sign-in shows a code for the phone, and Y opens the phone
// companion for keys and logins); (3) on a BC-250, guided tuning, optional,
// skipped with one press; (last) ready, with the buttons worth knowing.
// (Frame generation needs a paid program: it is in System, not here.) Saves brought on a USB stick are set up silently.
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
            if (!page || e || !r || page.finishing) return      // the last step was answered: it stays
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
        const rows = accounts.slice(0, accounts.length > 6 ? 5 : 6).map(a => ({ label: a.name, value: qsTr("Will be copied") }))
        if (accounts.length > 6) rows.push({ label: qsTr("And more"), value: qsTr("%1 accounts").arg(Format.number(accounts.length - 5)) })
        if ((page.seedStatus.accounts || []).some(a => a.id === "settings"))
            rows.push({ label: qsTr("Settings"), value: qsTr("Will be copied") })
        return rows
    }
    property var unlocked: null
    property int pinWait: 0
    function refreshSeed() {
        Backend.call("seed.status", {}, (r, e) => {
            if (!page || e || !r || page.finishing) return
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
                // Copied, that is all that is known: a store can still ask again.
                const n = (r.applied || []).filter(a => a.indexOf(":") < 0 && !a.endsWith("-runtime")).length
                const names = page.seedStatus.accounts || []
                const failed = Object.keys(r.failed || {}).map(id => (names.find(a => a.id === id) || { name: id }).name)
                if (failed.length) page.shell.toast(qsTr("Could not be copied: %1").arg(failed.join(", ")), "warn")
                else page.shell.toast(n === 1 ? qsTr("1 account copied") : qsTr("%1 accounts copied").arg(Format.number(n)), "good")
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
                        clientOnly: clientOnly, numbered: true, onSignedIn: () => page.past("steam") })
    }
    Timer {
        interval: 1000
        repeat: true
        running: page.pinWait > 0
        onTriggered: page.pinWait = Math.max(0, page.pinWait - 1)
    }
    readonly property var ids: {
        const base = ["welcome"].concat(askSteam ? ["steam"] : [])
                                .concat(askTime ? ["time"] : []).concat(["region", "accounts"])
                                .concat(Ui.hardwareProfile === "bc250" ? ["bc250"] : []).concat(["ready"])
        if (!askPin) return base
        const after = Math.max(0, base.indexOf(pinAfter))
        return base.slice(0, after + 1).concat(["pin"]).concat(base.slice(after + 1))
    }
    readonly property string at: ids[step] || "ready"
    Component.onCompleted: { refreshTime(); refreshSeed(); checkSteam() }
    function zoneLabel(id) {
        const z = (page.tz.zones || []).find(x => x.id === id)
        return z ? z.city : ""
    }

    function openZones() {
        page.shell.push(Qt.resolvedUrl("TimeZonePage.qml"), { shell: page.shell,
                        onChosen: () => { page.refreshTime(); page.past("time") } })
    }
    function openRegional() {
        page.shell.push(Qt.resolvedUrl("RegionalPage.qml"), { shell: page.shell,
                        view: "formats", onChosen: () => page.past("region") })
    }

    // On to the next step when what a step was waiting for is done, if the
    // player is still on it (Later or B may have been pressed meanwhile).
    function past(id) { if (page.at === id) page.step++ }

    property string finishError: ""
    property bool leaving: false
    readonly property bool finishing: leaving || Busy.on("setup-finish")
    function finish() {
        if (finishing) return
        const sh = shell
        const leave = () => {
            page.leaving = true
            // First setup only (not when setup is opened again from Settings):
            // the one-time library build, on its own screen. Asked before this
            // page goes, or Home would take presses until the answer.
            Backend.call("system.onboarding", {}, (o, e) => {
                sh.pop(page)
                // Not known: that page asks too, and has a way out.
                if (e || !o || !o.libraryBuilt) sh.push(Qt.resolvedUrl("LibrarySetupPage.qml"), { shell: sh })
            })
        }
        Busy.run("setup-finish", qsTr("Finishing…"), "system.finishOnboarding", {}, leave,
                 // Still here: this call starts the library too. Pressed again, it is tried again.
                 { failed: err => { page.finishError = err
                     sh.toast(err, "bad")
                     // An answer that came meanwhile was not used.
                     page.refreshTime()
                     page.refreshSeed()
                 } })
    }

    Keys.onPressed: (event) => {
        if (page.finishing) event.accepted = true
        else if (Buttons.is(event, Buttons.b) && step > 0) { Sounds.play("back"); step--; event.accepted = true }
        else if (Buttons.is(event, Buttons.start) && (at === "bc250" || at === "pin" || at === "steam")) { step++; event.accepted = true }   // skip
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
    // By name, not number: the PIN step can come in under the same number.
    // `focus`, not forceActiveFocus(): a step that changes under another page
    // (a sign-in) must not take the controller from it.
    onAtChanged: Qt.callLater(page.showStep)
    property string shownStep: "welcome"
    function showStep() {
        if (page.at === page.shownStep) return
        page.shownStep = page.at
        buttons.currentIndex = 0
        const current = page.at === "accounts" ? accounts : page.at === "pin" ? pinEntry : buttons
        for (const item of [accounts, pinEntry, buttons]) item.focus = item === current
    }
    // Back from guided tuning (done, or put off there): on to the next step.
    property bool bc250Opened: false
    onActiveFocusChanged: {
        if (activeFocus && at === "time") refreshTime()
        if (activeFocus && at === "bc250" && bc250Opened) { bc250Opened = false; step++ }
    }

    // The theme's page frame round it, as for every settings page (SubPage).
    readonly property string title: qsTr("Setup")
    readonly property bool busyScreen: true   // it must not be left
    onShellChanged: if (shell) shell.settingUp = true
    Component.onDestruction: if (shell) shell.settingUp = false
    readonly property string zone: ""
    readonly property var pane: null
    readonly property string detail: ""
    readonly property bool hasAside: false
    readonly property string loadError: ""
    function leaveBar() { body.focus = true }
    // The accounts list's A or Right: into the chosen one's options (DetailPanel).
    function enterOptions(list) { return side.enter(list) }
    readonly property var hints: at === "pin"
        ? [{ button: "a", text: qsTr("Type") }, { button: "x", text: qsTr("Delete") },
           { button: "y", text: qsTr("I don't have it") }, { button: "start", text: qsTr("Skip") }, { button: "b", text: qsTr("Back") }]
        : at === "accounts"
        ? [{ button: "a", text: qsTr("Select") }, { button: "y", text: qsTr("Type on your phone") },
           { button: "start", text: qsTr("Continue") }, { button: "b", text: qsTr("Back") }]
        : at === "bc250" || at === "steam"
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
          facts: page.seedRows() },
        region: { title: qsTr("Example"),
          facts: [
              { label: qsTr("Date"), value: Format.date(new Date(2026, 10, 23)) },
              { label: qsTr("Time"), value: Format.time(new Date(2026, 10, 23, 21, 5)) },
              { label: qsTr("Number"), value: Format.number(1234.5, 2) },
          ] },
        bc250: { title: qsTr("You can skip this"),
          facts: [
              { label: qsTr("What it does"), value: qsTr("More graphics cores, faster speeds") },
              { label: qsTr("How"), value: qsTr("Each step is tested") },
              { label: qsTr("Takes"), value: qsTr("About 20 minutes") },
          ],
          note: Theme.panes ? qsTr("It is also in Settings, BC-250 hardware.") : qsTr("It is also in System › Advanced › BC-250 hardware.") },
        ready: { title: qsTr("Good to know"),
          facts: [
              { label: qsTr("Pause a game"), value: qsTr("Press Guide") },
              { label: page.shell && page.shell.canSuspend ? qsTr("Sleep or turn off") : qsTr("Turn off"), value: qsTr("Hold Guide") },
              { label: qsTr("Accounts and Wi-Fi"), value: Theme.panes ? qsTr("Open Settings") : qsTr("Open System") },
          ],
          note: qsTr("Guide is the button with the logo, in the middle of the controller.") },
    })

    FocusScope {
        id: body
        focus: true
        x: page.area.x
        y: page.area.y
        width: page.area.width
        height: page.area.height
        Backing { quiet: true; target: column; padding: Theme.inset }
        // Inset, so the panel's edge is in line with the title, the list under
        // it and the panel beside it.
        readonly property int inset: Theme.boxed ? Theme.inset : 0
        Column {
            id: column
            x: body.inset + (Theme.panes ? 24 : 0); y: body.inset
            width: Theme.hubListWidth - 2 * body.inset
            spacing: 24
            readonly property string heading: ({ welcome: qsTr("Welcome"), pin: qsTr("Unlock your accounts"), steam: qsTr("Steam"), time: qsTr("Time zone"), region: qsTr("Dates and numbers"),
                         accounts: qsTr("Your accounts"), bc250: qsTr("BC-250 tuning"), ready: qsTr("Ready to play") })[page.at]
            Image {
                visible: page.at === "welcome"
                source: "qrc:/qt/qml/Mudos/assets/mudos-lockup-color-on-dark.svg"
                height: 52
                width: Math.round(height * 1452 / 480)
                sourceSize: Qt.size(315, 104)
                fillMode: Image.PreserveAspectFit
                smooth: true
            }
            Text {
                text: qsTr("Step %1").arg(Format.number(page.step + 1))   // no total: a PIN or Steam step can still join
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                font.weight: Theme.panes ? Theme.labelWeight : Theme.displayWeight
            }
            HeroTitle { visible: Theme.panes; width: page.width - 2 * Theme.margin; size: Theme.textHero; text: column.heading }
            Text {
                visible: !Theme.panes
                text: column.heading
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
                id: intro
                width: parent.width
                wrapMode: Text.WordWrap
                lineHeight: Theme.panes ? 1 : 1.2
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.panes ? Theme.textSmall : Theme.textBody
                text: ({
                    welcome: Boot.online ? qsTr("Let's get your games onto this console.") : Theme.panes ? qsTr("Let's get your games onto this console. Connect to Wi-Fi first, or do it later in Settings.") : qsTr("Let's get your games onto this console. Connect to Wi-Fi first, or do it later in System."),
                    pin: qsTr("Enter the 6-digit PIN Mudos Desktop showed when it made your USB stick."),
                    steam: page.steamAccount && !page.steamClient
                        ? qsTr("One more code to scan. Many games check with Steam before they start, and this lets them.")
                        : page.steamAccount ? qsTr("You are signed in to Steam.")
                        : qsTr("Steam needs you to scan two codes, one after the other. Open the Steam app on your phone to start."),
                    time: qsTr("Sets the clock on Home, in saves and in games."),
                    region: qsTr("Is this how you write them?"),
                    accounts: page.unlocked
                        ? qsTr("The accounts from your USB stick are on this console. Add any other store you use.")
                        : qsTr("Sign in to each store you use, now or later."),
                    bc250: qsTr("Your BC-250 can probably do more than it does now. Guided tuning finds out how much, safely."),
                    ready: page.finishError ? qsTr("Setup could not be finished: %1").arg(page.finishError)
                                              : qsTr("Next, Mudos finds your games and their pictures.")
                })[page.at]
            }
        }

        AccountsMenu {
            id: accounts
            visible: page.at === "accounts"
            anchors { left: parent.left; leftMargin: Theme.panes ? 24 : 0; top: column.bottom; topMargin: 24 + body.inset }
            width: Theme.hubListWidth
            height: parent.height - y
            shell: page.shell
            dialogParent: page
            deferRuntimes: true
            onContinued: page.past("accounts")
            offerContinue: true
            focus: page.at === "accounts"
            Keys.onPressed: (event) => {
                // Start leaves the list for the next step.
                if (Buttons.is(event, Buttons.start)) { page.step++; event.accepted = true }
            }
        }

        PinEntry {
            id: pinEntry
            anchors { left: column.left; top: column.bottom; topMargin: 24 + body.inset }
            visible: page.at === "pin"
            focus: page.at === "pin"
            busy: page.unlocking || page.pinWait > 0 || Busy.on("seed-discard")
            busyText: page.pinWait > 0 ? qsTr("Too many tries. Try again in %1 seconds.").arg(Format.number(page.pinWait))
                                       : Busy.text("seed-discard") || qsTr("Unlocking…")
            onSubmitted: (pin) => page.unlock(pin)
        }

        MenuList {
            id: buttons
            anchors { left: parent.left; leftMargin: Theme.panes ? 24 : 0; top: column.bottom; topMargin: 24 + body.inset }
            width: Theme.hubListWidth
            visible: page.at !== "accounts" && page.at !== "pin"
            focus: page.at !== "accounts" && page.at !== "pin"
            items: page.at === "welcome"
                ? (!Boot.online
                    ? [{ text: qsTr("Connect to Wi-Fi"), detail: qsTr("Offline"), action: () => page.shell.push(Qt.resolvedUrl("NetworkPage.qml"), { shell: page.shell }) },
                       { text: qsTr("Get started"), action: () => page.step = 1 }]
                    : [{ text: qsTr("Get started"), action: () => page.step = 1 }])
                : page.at === "steam"
                ? (page.steamAccount && page.steamClient
                    ? [{ text: qsTr("Continue"), action: () => page.step++ }]
                    : page.steamAccount
                    ? [{ text: qsTr("Scan the second code"), action: () => page.openSteam(true) },
                       { text: qsTr("Skip for now"), action: () => page.step++ }]
                    : [{ text: qsTr("Scan the codes"), action: () => page.openSteam(false) },
                       { text: qsTr("Skip for now"), action: () => page.step++ }])
                : page.at === "time"
                ? (page.tz.chosen
                    ? [{ text: qsTr("Continue"), detail: page.zoneLabel(page.tz.zone), action: () => page.step++ },
                       { text: qsTr("Choose another city"), action: () => page.openZones() }]
                    : page.tz.suggested
                    ? [{ text: qsTr("Use %1").arg(page.zoneLabel(page.tz.suggested)), detail: qsTr("Suggested"),
                         busy: Busy.text("timezone"),
                         action: () => Busy.run("timezone", qsTr("Setting the time zone…"), "system.setTimezone", { zone: page.tz.suggested },
                                                () => { page.refreshTime(); page.past("time") }) },
                       { text: qsTr("Choose another city"), action: () => page.openZones() }]
                    : [{ text: qsTr("Choose your time zone"), action: () => page.openZones() }])
                : page.at === "region"
                ? [{ text: qsTr("Continue"), action: () => page.step++ },
                   { text: qsTr("Change"), action: () => page.openRegional() }]
                    .concat(Regional.languages.length > 1 ? [{
                        text: qsTr("Choose language"),
                        action: () => page.shell.push(Qt.resolvedUrl("RegionalPage.qml"), { shell: page.shell, view: "language" })
                    }] : [])
                : page.at === "bc250"
                ? [{ text: qsTr("Skip for now"), action: () => page.step++ },
                   { text: qsTr("Tune my BC-250"),
                     action: () => { page.bc250Opened = true
                                     page.shell.push(Qt.resolvedUrl("Bc250GuidePage.qml"), { shell: page.shell, fromSetup: true }) } }]
                : [{ text: page.finishError ? qsTr("Try again") : qsTr("Start playing"), busy: page.finishing ? qsTr("Finishing…") : "", action: () => page.finish() }]
        }

        DetailPanel {
            id: side
            // Only where it adds something the step does not say itself.
            visible: Object.keys(detail).length > 0
            anchors { left: parent.left; leftMargin: Theme.hubListWidth + (Theme.panes ? 110 : 48); right: parent.right; top: parent.top; topMargin: Theme.panes ? column.y + intro.y : 0 }   // clear of a long title
            // Never past the area: the Ready to play list ran into the hint bar.
            maxHeight: parent.height - y
            height: Math.min(implicitHeight, maxHeight)
            detail: page.at === "accounts" ? (accounts.currentPanel || {}) : (page.panels[page.at] || {})
        }
    }
    HintBar {   // (elsewhere the frame has them)
        visible: Theme.panes && hints.length > 0
        areas: false
        anchors { right: parent.right; bottom: parent.bottom; rightMargin: rise; bottomMargin: rise }
        hints: Theme.panes ? page.hints : []
    }
    ConfirmDialog { id: confirm; parent: page; anchors.fill: parent; returnFocus: pinEntry }
}
