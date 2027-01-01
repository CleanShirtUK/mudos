import QtQuick
import Mudos

// Console settings and tools, all reachable with the controller: the sections
// on the left, the chosen one's settings, each with how it stands, on the
// right. A or Right goes in, B or Left comes back. Tools (files from your
// phone, downloads) are in a section, not a space of their own (OBS-05).
FocusScope {
    id: tab
    // Its hints, for a bar shared between spaces (its layout sets ownHints
    // false and draws them itself: one bar that rolls, not two crossing).
    property bool ownHints: true
    readonly property var hints: tab.flat ? [{ button: "a", text: qsTr("Open") }, { button: "b", text: qsTr("Back") }] : tab.inside ? [{ button: "a", text: qsTr("Open") }, { button: "b", text: qsTr("Back") }]
                                                 : [{ button: "a", text: qsTr("Open") }]
    property var shell
    property real topInset: 150      // room for the layout's own bar
    property bool showTitle: true    // off where the layout names the space itself
    readonly property real side: Theme.margin   // from the edges
    property var storage: ({})
    property var remote: ({})
    property var updates: ({})
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method === "remote.changed") { tab.remote = params; tab.told("remote") }
            else if (method === "updates.changed") { tab.updates = params; tab.told("updates") }
        }
    }
    property var runnersInfo: ({ installed: [], defaultProton: "" })
    property var metadata: ({})
    property var streaming: ({})
    property var homeSaves: ({})
    property var perfOverlay: ({ level: 0, installed: false })
    property var timezone: ({})
    property var netStatus: ({ connection: "", address: "", kind: "", signal: 0 })   // online: unknown until answered
    property var bc250: ({ sensors: {}, cu: { activeCus: 24 }, fan: { preset: "balanced" } })

    function open(file, props) {
        shell.push(Qt.resolvedUrl(file), Object.assign({ shell: shell }, props || {}))
    }
    // Which replies are in (by name): a row whose value is not known yet
    // shows a placeholder line in its place, never a stand-in such as "UTC"
    // or "Off" that then changes (no pop-in).
    property var known: ({})
    // And which could not be read, last time: said so, never a guess.
    property var failed: ({})
    readonly property string unread: qsTr("Couldn't check")
    function arrived(name, bad) {
        if (!known[name]) known = Object.assign({}, known, { [name]: true })
        if (!!failed[name] !== !!bad) failed = Object.assign({}, failed, { [name]: !!bad })
    }
    // The newest question or news about each: an older question's answer is not kept.
    property var newest: ({})
    function told(name) { newest[name] = (newest[name] || 0) + 1; arrived(name, false) }
    // Asks, keeps a good answer (an older one stays, if there is one).
    function read(name, method, keep) {
        const mine = newest[name] = (newest[name] || 0) + 1
        Backend.call(method, {}, (r, e) => {
            if (mine !== tab.newest[name]) return
            const good = !e && !!r
            if (good) keep(r)
            tab.arrived(name, !good)
        })
    }
    function refresh() {
        read("storage", "system.storage", r => tab.storage = r)
        read("remote", "remote.status", r => tab.remote = r)
        read("updates", "updates.status", r => tab.updates = r)
        read("runners", "runners.list", r => tab.runnersInfo = r)
        read("artwork", "metadata.status", r => tab.metadata = r)
        read("streaming", "streaming.status", r => tab.streaming = r)
        read("saves", "saves.homeStatus", r => tab.homeSaves = r)
        read("perf", "perfoverlay.status", r => tab.perfOverlay = r)
        read("network", "network.status", r => tab.netStatus = r)
        read("timezone", "system.timezone", r => tab.timezone = { zone: r.zone, chosen: r.chosen })
        if (Ui.hardwareProfile === "bc250") read("bc250", "bc250.status", r => tab.bc250 = r)
        tools.refresh()
    }
    // The tools' rows and their state; never drawn itself.
    ToolsTab { id: tools; shell: tab.shell; visible: false; enabled: false; focus: false }
    readonly property var toolItems: tools.items
    onActiveFocusChanged: if (activeFocus) refresh()
    // Drawn behind the boot screen (a layout that warms it): its values come
    // then, so the first visit swaps no placeholders for them.
    onVisibleChanged: if (visible && Motion.booting) refresh()

    readonly property var accounts: Backend.providers.filter(p => p.needsAccount)
    readonly property var themeName: ((Themes.available.find(t => t.id === Themes.current) || {}).name || "")

    // `id` names the row for the sections below; every row must be in one
    // (daemon/tests/test_shell_settings.py), or this menu never shows it.
    readonly property var items: [
        { id: "network", text: qsTr("Network & Wi-Fi"), icon: "wifi",
          // Not answered yet (just after a start): not "Offline".
          detail: failed.network ? unread : netStatus.available === false ? qsTr("Unavailable")
                : netStatus.online === undefined ? qsTr("Checking…") : netStatus.online ? (netStatus.connection || qsTr("Online")) : qsTr("Offline"),
          pending: netStatus.online === undefined && !failed.network,
          action: () => tab.open("NetworkPage.qml"),
          panel: { title: qsTr("Network & Wi-Fi"),
                   about: netStatus.online === false && netStatus.available !== false && !failed.network ? qsTr("Join a Wi-Fi network, or plug in a network cable.") : "",
                   facts: failed.network || netStatus.available === false ? [] : netStatus.online ? [
                       { label: qsTr("Connected to"), value: netStatus.connection || "—" },
                       { label: qsTr("Address"), value: netStatus.address || "—" },
                   ] : netStatus.online === undefined ? [   // not a panel with only a title
                       { label: qsTr("Connected to"), value: "", pending: true },
                       { label: qsTr("Address"), value: "", pending: true },
                   ] : [] } },
        { id: "artwork", text: qsTr("Artwork and game details"), icon: "picture",
          subtitle: qsTr("Where pictures and descriptions come from"),
          action: () => tab.open("MetadataPage.qml"),
          panel: { title: qsTr("Artwork and game details"),
                   about: qsTr("Pictures and descriptions come from your stores by themselves. With two free website accounts, Mudos can fill in what is missing."),
                   facts: [
                       { label: "IGDB", value: failed.artwork ? unread : metadata.igdb ? qsTr("In use") : qsTr("Not used") },
                       { label: "SteamGridDB", value: failed.artwork ? unread : metadata.sgdb ? qsTr("In use") : qsTr("Not used") },
                   ].concat(metadata.running ? [{ label: qsTr("Looking up"), value: metadata.total
                                ? qsTr("%1 of %2").arg(Format.number(metadata.done)).arg(Format.number(metadata.total)) : "…" }]
                          : metadata.error ? [{ label: qsTr("Last search"), value: metadata.error, tone: "bad" }] : []) } },
        { id: "accounts", text: qsTr("Accounts"), icon: "key",
          detail: qsTr("%1 of %2 signed in").arg(Format.number(accounts.filter(p => p.account).length)).arg(Format.number(accounts.length)),
          action: () => tab.open("AccountsPage.qml"),
          panel: { title: qsTr("Accounts"),
                   about: qsTr("Sign in to a store to see and install the games you own there."),
                   facts: accounts.map(p => ({ label: p.name,
                                               value: !p.account ? qsTr("Not signed in")
                                                    : p.client && !p.client.signedIn ? qsTr("One more sign-in needed") : p.account.name,
                                               tone: p.account && p.client && !p.client.signedIn ? "warn" : "" })) } },
        { id: "appearance", text: qsTr("Appearance"), icon: "palette",
          detail: themeName,
          action: () => tab.open("AppearancePage.qml"),
          panel: { title: qsTr("Appearance"),
                   about: qsTr("The console's theme and its colour."),
                   facts: [{ label: qsTr("Theme"), value: themeName }, { label: qsTr("Colour"), value: Theme.currentFlavour.name }] } },
        { id: "controllers", text: qsTr("Controllers"), icon: "gamepad",
          detail: qsTr("%1 connected").arg(Format.number(Gamepad.controllers.length)),
          action: () => tab.open("ControllersPage.qml"),
          panel: { title: qsTr("Controllers"),
                   about: Gamepad.controllers.length ? "" : qsTr("None connected. Plug one in, or open this page to pair one."),
                   facts: Gamepad.controllers.map(c => ({
                       label: c.player >= 0 ? qsTr("Player %1").arg(Format.number(c.player + 1)) : qsTr("Not playing"),
                       value: c.wired ? qsTr("%1, wired").arg(c.name)
                              : c.battery >= 0 ? qsTr("%1, %2%").arg(c.name).arg(Format.number(c.battery)) : c.name,
                       tone: !c.wired && c.battery >= 0 && c.battery <= 15 ? "bad" : "" })) } },
        { id: "perf", text: qsTr("Performance overlay"), icon: "speed",
          detail: failed.perf ? unread : tab.shell ? tab.shell.perfLevelName(tab.perfOverlay.level) : qsTr("Off"),
          pending: !tab.known.perf,
          action: () => tab.open("PerfOverlayPage.qml"),
          panel: { title: qsTr("Performance overlay"),
                   about: qsTr("Shows how fast a game is running, and how hot the console is, in a corner while you play."),
                   facts: tab.known.perf && !failed.perf && !tab.perfOverlay.installed ? [
                       { label: qsTr("Status"), value: qsTr("Not installed"), tone: "warn" },
                   ] : [] } },
        { id: "streaming", text: qsTr("Streaming"), icon: "stream",
          subtitle: qsTr("Play on a phone, tablet, TV or computer"),
          detail: failed.streaming ? unread : !streaming.installed ? "" : streaming.enabled ? qsTr("On") : qsTr("Off"),
          action: () => tab.open("StreamingPage.qml"),
          panel: { title: qsTr("Streaming"),
                   about: qsTr("Play this console's games on a phone, tablet, TV or computer, with the free Moonlight app."),
                   facts: streaming.enabled ? [
                       { label: qsTr("Paired devices"), value: Format.number((streaming.devices || []).length) },
                   ] : [] } },
        { id: "storage", text: qsTr("Storage"), icon: "disk",
          detail: failed.storage ? unread : storage.total ? qsTr("%1 free").arg(Format.bytes(storage.free)) : "",
          pending: !tab.known.storage,
          action: () => tab.open("StoragePage.qml"),
          panel: { title: qsTr("Storage"),
                   about: qsTr("See what fills each drive, move or uninstall games, and set up a memory card or USB drive."),
                   facts: storage.total ? [
                       { label: qsTr("Free"), value: Format.bytes(storage.free), tone: storage.free < storage.total * 0.05 ? "warn" : "" },
                       { label: qsTr("Used"), value: Format.bytes(storage.used) },
                   ] : [] } },
        { id: "runners", text: qsTr("Windows games"), icon: "tools",
          subtitle: qsTr("Which version of Proton they use"),
          action: () => tab.open("RunnersPage.qml"),
          panel: { title: qsTr("Windows games"),
                   about: qsTr("Windows games run through a program called Proton. Mudos picks a version that works for each game; here you can choose another or get newer ones."),
                   facts: [{ label: qsTr("Version used"), value: failed.runners ? unread : tab.runnersInfo.defaultProton || qsTr("Automatic") }] } },
        { id: "saves", text: qsTr("Saves"), icon: "folder",
          subtitle: qsTr("Copies of the saves your stores don't keep"),
          // An address from setup whose key was never added: say it is
          // unfinished, not just off (B12).
          detail: failed.saves ? unread : homeSaves.on ? (homeSaves.cloud || qsTr("Home computer")) : homeSaves.host && !homeSaves.hostKey ? qsTr("Finish setting up") : "",
          action: () => tab.open("HomeSavesPage.qml"),
          panel: { title: qsTr("Saves"),
                   about: qsTr("Most stores keep your saves online by themselves. For games that don't, Mudos can copy the saves to a computer at home."),
                   facts: [{ label: homeSaves.cloud ? qsTr("Copied to") : qsTr("Home computer"), value: failed.saves ? unread : homeSaves.on ? (homeSaves.cloud || homeSaves.host)
                                                        : homeSaves.host && !homeSaves.hostKey ? qsTr("Needs your password once")
                                                        : homeSaves.cloud || homeSaves.host ? qsTr("Off") : qsTr("Not set up"),
                             tone: !homeSaves.on && homeSaves.host && !homeSaves.hostKey ? "warn" : "" }] } },
        Ui.hardwareProfile === "bc250"
            ? { id: "bc250", text: qsTr("BC-250 hardware"), icon: "sparkle",
                detail: bc250.sensors && bc250.sensors.cpuTempC != null ? Format.temperature(bc250.sensors.cpuTempC) : "",
                action: () => tab.open("Bc250TuningPage.qml"),
                panel: { title: qsTr("BC-250 hardware"),
                         about: qsTr("Unlock more graphics power, and set speeds, cooling and graphics memory. Every change is tested, and one reset puts it all back."),
                         facts: [
                             { label: qsTr("Graphics cores"), value: qsTr("%1 of 40").arg(Format.number(bc250.cu ? bc250.cu.activeCus : 24)) },
                             { label: qsTr("Processor temperature"), value: bc250.sensors && bc250.sensors.cpuTempC != null ? Format.temperature(bc250.sensors.cpuTempC) : "—" },
                             { label: qsTr("Fan"), value: bc250.sensors && bc250.sensors.fanRpm != null ? qsTr("%1 RPM").arg(Format.number(bc250.sensors.fanRpm)) : "—" },
                         ] } } : null,
        { id: "updates", text: qsTr("Updates"), icon: "download",
          detail: Boot.bootedSnapshot >= 0 ? qsTr("Earlier version running")
                  : (tab.updates.run || {}).state === "running" ? qsTr("Updating…")
                  : tab.updates.restart ? qsTr("Restart to finish")
                  : failed.updates ? unread
                  : tab.updates.systemAvailable ? qsTr("Update available") : "",
          action: () => tab.open("UpdatesPage.qml"),
          panel: { title: qsTr("Updates"),
                   about: Boot.bootedSnapshot >= 0
                        ? qsTr("The console started from an earlier version (number %1). Open this page to keep it, or to go back to the latest one.").arg(Format.number(Boot.bootedSnapshot))
                        : qsTr("Games and apps update by themselves when nothing is playing. Mudos and the system wait for you."),
                   facts: [
                       { label: qsTr("Mudos"),
                         value: tab.updates.release ? qsTr("%1 is ready").arg(tab.updates.release.tag)
                                : ((tab.updates.installed || {}).tag || ((tab.updates.installed || {}).commit || "").slice(0, 7) || "—") },
                       { label: qsTr("System"),
                         value: failed.updates ? unread : tab.updates.checking ? qsTr("Checking…")
                                : tab.updates.packages
                                  ? (tab.updates.packages === 1 ? qsTr("1 update") : qsTr("%1 updates").arg(Format.number(tab.updates.packages)))
                                  : tab.updates.error ? qsTr("Couldn’t check")
                                  : tab.updates.unavailable ? qsTr("Unavailable")
                                  : tab.updates.checked ? qsTr("Up to date") : qsTr("Not checked yet"),
                         tone: tab.updates.error && !tab.updates.packages ? "bad" : "" },
                   ] } },
        { id: "timezone", text: qsTr("Time zone"), icon: "clock",
          detail: failed.timezone ? unread : tab.timezone.zone ? tab.timezone.zone.split("/").pop().replace(/_/g, " ") : "UTC",
          pending: !tab.known.timezone,
          action: () => tab.open("TimeZonePage.qml"),
          panel: { title: qsTr("Time zone"),
                   about: qsTr("Sets the clock on Home, in saves and in games.") } },
        { id: "region", text: qsTr("Language and region"), icon: "globe",
          detail: Regional.formatId ? Regional.formatLabel : qsTr("System default"),
          action: () => tab.open("RegionalPage.qml"),
          panel: { title: qsTr("Language and region"),
                   about: qsTr("How the console writes dates, times and numbers.") } },
        { id: "reset", text: qsTr("Reset"), icon: "restart",
          subtitle: qsTr("Start again, or erase everything"),
          action: () => tab.open("ResetPage.qml"),
          panel: { title: qsTr("Reset"),
                   about: qsTr("Put the settings back to how they started and keep your games, or erase everything before you give the console away.") } },
        { id: "remote", text: qsTr("Remote access"), icon: "tools",
          subtitle: qsTr("For support and developers"),
          detail: failed.remote ? unread : tab.remote.enabled ? qsTr("On") : qsTr("Off"),
          action: () => tab.open("RemoteAccessPage.qml"),
          panel: { title: qsTr("Remote access"),
                   about: qsTr("For support and developers: control the console with typed commands from a computer at home, or save its logs. Leave it off if unsure.") } },
        { id: "display", text: qsTr("Display & sleep"), icon: "moon",
          detail: tab.shell && tab.shell.idle ? (tab.shell.idle.offMinutes ? qsTr("Off after %1 min").arg(Format.number(tab.shell.idle.offMinutes)) : qsTr("Always on")) : "",
          action: () => tab.open("DisplaySleepPage.qml"),
          panel: { title: qsTr("Display & sleep"),
                   about: qsTr("How long the console waits, with nothing pressed, before it saves power."),
                   facts: tab.shell && tab.shell.idle ? [
                       { label: qsTr("Refresh rate"), value: !Gamescope.available ? qsTr("Not available")
                           : (tab.shell.display && tab.shell.display.refreshHz > 0 ? qsTr("%1 Hz").arg(Format.number(tab.shell.display.refreshHz))
                           : (Gamescope.refreshRate > 0 ? qsTr("Auto (%1 Hz)").arg(Format.number(Gamescope.refreshRate)) : qsTr("Auto"))) },
                       { label: qsTr("Dim"), value: tab.shell.idle.dimMinutes ? qsTr("%1 min").arg(Format.number(tab.shell.idle.dimMinutes)) : qsTr("Never") },
                       { label: qsTr("Display off"), value: tab.shell.idle.offMinutes ? qsTr("%1 min").arg(Format.number(tab.shell.idle.offMinutes)) : qsTr("Never") },
                       { label: qsTr("Sleep"), value: tab.shell.idle.sleepMinutes ? qsTr("%1 min").arg(Format.number(tab.shell.idle.sleepMinutes)) : qsTr("Never") },
                   ] : [] } },
        { id: "quick", text: qsTr("Quick settings"), icon: "volume",
          action: () => tab.shell.openHomeQuick(),
          panel: { title: qsTr("Quick settings"),
                   about: Ui.hardwareProfile === "handheld" ? qsTr("Sound, Bluetooth, brightness and more.") : qsTr("Sound, Bluetooth and more.") } },
        { id: "power", text: qsTr("Power"), icon: "power",
          action: () => tab.shell.openPowerMenu(),
          panel: { title: qsTr("Power"), about: tab.shell && tab.shell.canSuspend ? qsTr("Sleep, restart or turn off the console.")
                                                                             : qsTr("Restart or turn off the console."),
                   note: qsTr("Hold the Guide button to open this from anywhere, also during a game.") } },
        { id: "about", text: qsTr("About this console"), icon: "about",
          action: () => tab.open("AboutPage.qml"),
          panel: { title: qsTr("About this console"),
                   facts: [{ label: qsTr("Version"), pending: !tab.known.updates,
                             value: !tab.known.updates ? "" : failed.updates ? unread : Format.release(tab.updates.installed) || qsTr("Not a release") }]
                          .concat(Backend.connected ? [] : [{ label: qsTr("Mudos service"), value: qsTr("Not running"), tone: "bad" }]) } },
    ].filter(x => x)

    // The sections and their settings. (`items` stays flat for the layouts
    // that draw their own list.)
    function rows(ids) { return ids.map(id => tab.items.find(r => r.id === id)).filter(x => x) }
    readonly property var sections: [
        { text: qsTr("Console"), icon: "gear",
          rows: rows(["network", "controllers", "quick", "storage", "updates", "timezone", "region", "power", "about"]) },
        { text: qsTr("Files and downloads"), icon: "folder",
          rows: tab.toolItems.filter(r => r.id !== "framegen") },
        { text: qsTr("Accounts and saves"), icon: "user",
          rows: rows(["accounts", "saves", "streaming"]) },
        { text: qsTr("Appearance and display"), icon: "palette",
          rows: rows(["appearance", "display", "perf"]).concat(tab.toolItems.filter(r => r.id === "framegen")) },
        { text: qsTr("Advanced"), icon: "tools",
          rows: rows(["runners", "artwork", "bc250", "remote", "reset"]) },
    ].filter(g => (g.rows || []).length > 0)
    // Hard-edged: the sections are in the bar at the top (TopBar), one at a time.
    readonly property bool flat: Theme.panes
    readonly property var barTabs: sections.map(s => s.text)
    property int section: 0
    readonly property int barAt: section
    function openAt(i) { section = i; settings.currentIndex = 0 }
    readonly property bool inside: !flat && settings.activeFocus
    readonly property real listTop: tab.topInset + (tab.showTitle ? 90 : 0)
    Text {
        visible: tab.showTitle
        x: tab.side
        y: tab.topInset
        text: qsTr("System")
        color: Theme.text
        font.family: Theme.displayFont
        font.capitalization: Theme.displayCaps
        font.letterSpacing: Theme.displaySpacing
        font.pixelSize: Theme.textTitle
        font.weight: Theme.displayWeight
    }
    MenuList {
        id: menu
        visible: !tab.flat
        focus: !tab.flat
        marks: true
        x: tab.side
        y: tab.listTop
        width: Math.min(560, Math.round((tab.width - 2 * tab.side) * 0.36))
        height: parent.height - y - 150
        items: tab.sections.map(g => ({ text: g.text, icon: g.icon, action: () => tab.enter() }))
        onCurrentIndexChanged: if (!tab.flat) settings.currentIndex = 0
        Keys.onRightPressed: { tab.enter(); Sounds.play("move") }
    }
    function enter() { settings.forceActiveFocus() }
    MenuList {
        id: settings
        focus: tab.flat
        x: tab.flat ? Theme.margin - 24 : menu.x + menu.width + 32
        y: tab.listTop
        width: tab.flat ? Theme.listWidth : parent.width - x - tab.side
        height: parent.height - y - (tab.flat ? 120 : 150)
        // Every one of a section's settings shows at once, on any screen.
        rowHeight: tab.flat ? Theme.row : Math.max(60, Math.min(Theme.row, Math.floor((height - topMargin - bottomMargin + spacing) / 9) - spacing))
        items: ((tab.sections[tab.flat ? tab.section : menu.currentIndex] || {}).rows || [])
            .map(r => ({ text: r.text, enabled: r.enabled, busy: r.busy, action: r.action }))
        Keys.onPressed: (event) => {
            if (tab.flat) return
            if (event.key === Qt.Key_Left || Buttons.is(event, Buttons.b)) {
                Sounds.play("back"); menu.forceActiveFocus(); event.accepted = true
            }
        }
    }
    HintBar {
        pill: !tab.flat
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin
                  rightMargin: Theme.margin; bottomMargin: Theme.panes ? rise : 48 }
        hints: tab.hints
        docked: !tab.ownHints
    }
}
