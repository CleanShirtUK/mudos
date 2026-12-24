import QtQuick
import Mudos

// Console settings and tools, all reachable with the controller: the list on
// the left, the selected row's state on the right. Tools (frame generation,
// files from your phone, downloads) are a group here, not a space of their
// own (OBS-05).
FocusScope {
    id: tab
    // Its hints, for a bar shared between spaces (LiquidHome sets ownHints
    // false and draws them itself: one bar that rolls, not two crossing).
    property bool ownHints: true
    readonly property var hints: tab.group !== "" ? [{ button: "a", text: qsTr("Open") }, { button: "b", text: qsTr("Back") }]
                                                 : [{ button: "a", text: qsTr("Open") }]
    property var shell
    property real topInset: 150      // room for the layout's own bar
    // A footer band the layout draws at the bottom of this space (Blades):
    // the content stops above it and the hints sit in it, with no fade.
    property real footer: 0
    property bool showTitle: true
    readonly property real side: footer > 0 ? 6 : Theme.margin   // from the edges    // off where the layout names the space itself
    property var storage: ({})
    property var remote: ({})
    property var updates: ({})
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method === "remote.changed") tab.remote = params
            else if (method === "updates.changed") tab.updates = params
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
    function arrived(name) { if (!known[name]) known = Object.assign({}, known, { [name]: true }) }
    function refresh() {
        Backend.call("system.storage", {}, (r, e) => { if (!e) tab.storage = r; tab.arrived("storage") })
        Backend.call("remote.status", {}, (r, e) => { if (!e && r) tab.remote = r })
        Backend.call("updates.status", {}, (r, e) => { if (!e && r) tab.updates = r; tab.arrived("updates") })
        Backend.call("runners.list", {}, (r, e) => { if (!e && r) tab.runnersInfo = r })
        Backend.call("metadata.status", {}, (r, e) => { if (!e) tab.metadata = r })
        Backend.call("streaming.status", {}, (r, e) => { if (!e) tab.streaming = r })
        Backend.call("saves.homeStatus", {}, (r, e) => { if (!e) tab.homeSaves = r })
        Backend.call("perfoverlay.status", {}, (r, e) => { if (!e) tab.perfOverlay = r; tab.arrived("perf") })
        Backend.call("network.status", {}, (r, e) => { if (!e && r) tab.netStatus = r })
        Backend.call("system.timezone", {}, (r, e) => { if (!e && r) tab.timezone = { zone: r.zone, chosen: r.chosen }; tab.arrived("timezone") })
        if (Ui.hardwareProfile === "bc250")
            Backend.call("bc250.status", {}, (r, e) => { if (!e && r) tab.bc250 = r })
        tools.refresh()
    }
    // The tools' rows and their state; never drawn itself.
    ToolsTab { id: tools; shell: tab.shell; visible: false; enabled: false; focus: false }
    readonly property var toolItems: tools.items
    onActiveFocusChanged: if (activeFocus) refresh()
    // Drawn behind the boot screen (LiquidHome's warming): its values come
    // then, so the first visit swaps no placeholders for them.
    onVisibleChanged: if (visible && Motion.booting) refresh()

    readonly property var accounts: Backend.providers.filter(p => p.needsAccount)
    readonly property var themeName: ((Themes.available.find(t => t.id === Themes.current) || {}).name || "")

    readonly property var items: [
        { text: "Network & Wi-Fi", icon: "wifi",
          // Not answered yet (just after a start): not "Offline".
          detail: netStatus.online === undefined ? "Checking…" : netStatus.online ? (netStatus.connection || "Online") : "Offline",
          pending: netStatus.online === undefined,
          action: () => tab.open("NetworkPage.qml"),
          panel: { title: "Network & Wi-Fi",
                   about: "Connect to Wi-Fi networks, check signal strength, or view your console's IP address.",
                   facts: [
                       { label: "Status", value: netStatus.online === undefined ? "Checking…" : netStatus.online ? "Online" : "Not connected",
                         tone: netStatus.online === undefined ? "" : netStatus.online ? "good" : "warn" },
                       { label: "Connection", value: netStatus.connection || "—" },
                       { label: "IP address", value: netStatus.address || "—" },
                   ] } },
        { text: "Artwork & Game Info", icon: "picture",
          detail: metadata.igdb && metadata.sgdb ? "Enhanced" : "",
          action: () => tab.open("MetadataPage.qml"),
          panel: { title: "Artwork & Game Info",
                   about: "Games get artwork from their stores without any setup. Optional: free IGDB and "
                        + "SteamGridDB keys add richer descriptions, series and more artwork. Skip anytime.",
                   facts: [
                       { label: "IGDB (optional)", value: metadata.igdb ? "Key saved" : "Not used", tone: metadata.igdb ? "good" : "" },
                       { label: "SteamGridDB (optional)", value: metadata.sgdb ? "Key saved" : "Not used", tone: metadata.sgdb ? "good" : "" },
                       { label: "Lookups", value: metadata.running ? (metadata.total ? "Looking up " + metadata.done + " of " + metadata.total : "Looking up…")
                                                : metadata.error ? metadata.error : "Up to date",
                         tone: metadata.error ? "bad" : "" },
                   ] } },
        { text: "Accounts", icon: "key",
          detail: accounts.filter(p => p.account).length + " of " + accounts.length + " signed in",
          action: () => tab.open("AccountsPage.qml"),
          panel: { title: "Accounts",
                   about: "Each store is signed in to once, here; the console keeps you signed in.",
                   facts: accounts.map(p => ({ label: p.name,
                                               value: p.account ? p.account.name : "Not signed in",
                                               tone: p.account ? "" : "warn" }))
                          .concat(accounts.filter(p => p.client && p.account && !p.client.signedIn).map(p => ({
                              label: p.name + " (some games)", value: "Needs signing in", tone: "warn" }))) } },
        { text: "Appearance", icon: "palette",
          detail: themeName,
          action: () => tab.open("AppearancePage.qml"),
          panel: { title: "Appearance",
                   about: "The console's look: its theme, and the colour it is drawn in.",
                   facts: [{ label: "Theme", value: themeName }, { label: "Colour", value: Theme.currentFlavour.name }] } },
        { text: "Controllers", icon: "gamepad",
          detail: Gamepad.controllers.length + " connected",
          action: () => tab.open("ControllersPage.qml"),
          panel: { title: "Controllers",
                   about: Gamepad.controllers.length ? "Connected now. Open to see which is which: the one you pick rumbles."
                                                     : "No controllers connected. Pair one over Bluetooth or plug one in.",
                   facts: Gamepad.controllers.map(c => ({
                       label: c.player >= 0 ? "Player " + (c.player + 1) : "Not playing",
                       value: c.name + (c.wired ? ", wired" : c.battery >= 0 ? ", " + c.battery + "%" : ""),
                       tone: !c.wired && c.battery >= 0 && c.battery <= 15 ? "bad" : "" })) } },
        { text: "Performance overlay", icon: "sparkle",
          detail: tab.shell ? tab.shell.perfLevelName(tab.perfOverlay.level) : "Off",
          pending: !tab.known.perf,
          action: () => tab.open("PerfOverlayPage.qml"),
          panel: { title: "Performance overlay",
                   about: "Frame rate, temperatures and more, shown in a corner while you play. "
                        + "Choose how much here; the Guide menu changes it during a game.",
                   facts: [
                       { label: "Default", value: tab.shell ? tab.shell.perfLevelName(tab.perfOverlay.level) : "Off",
                         tone: tab.perfOverlay.level > 0 ? "good" : "" },
                       { label: "Overlay", value: tab.perfOverlay.installed ? "Ready" : "Not installed",
                         tone: tab.perfOverlay.installed ? "good" : "warn" },
                   ] } },
        { text: "Streaming", icon: "stream",
          detail: !streaming.installed ? "" : streaming.enabled ? "On" : "Off",
          action: () => tab.open("StreamingPage.qml"),
          panel: { title: "Streaming",
                   about: "Play the console on a phone, tablet, TV or computer with Moonlight.",
                   facts: [
                       { label: "Status", value: !streaming.installed ? "Not installed" : streaming.enabled ? "On" : "Off",
                         tone: streaming.enabled ? "good" : "" },
                       { label: "Paired devices", value: String((streaming.devices || []).length) },
                   ] } },
        { text: "Storage", icon: "disk",
          detail: storage.total ? Format.bytes(storage.free) + " free" : "",
          pending: !tab.known.storage,
          action: () => tab.open("StoragePage.qml"),
          panel: { title: "Storage",
                   about: "Manage internal storage, microSD cards, USB drives, default install location, and move games between drives.",
                   facts: storage.total ? [
                       { label: "Free", value: Format.bytes(storage.free), tone: storage.free < storage.total * 0.05 ? "warn" : "good" },
                       { label: "Used", value: Format.bytes(storage.used) },
                       { label: "Drive size", value: Format.bytes(storage.total) },
                   ] : [] } },
        { text: "Windows Game Compatibility Settings", icon: "tools",
          detail: "",
          action: () => tab.open("RunnersPage.qml"),
          panel: { title: "Windows Game Compatibility",
                   about: "Windows games play here through Proton, a compatibility layer. Mudos picks a good "
                        + "version for each game by itself; here you can choose your own default or get newer versions.",
                   facts: [
                       { label: "Default", value: tab.runnersInfo.defaultProton || "Automatic", tone: tab.runnersInfo.defaultProton ? "good" : "" },
                       { label: "Installed builds", value: String((tab.runnersInfo.installed || []).length) },
                   ] } },
        { text: "Saves", icon: "folder",
          // An address from setup whose key was never added: say it is
          // unfinished, not just off (B12).
          detail: homeSaves.on ? "Home server" : homeSaves.host && !homeSaves.hostKey ? "Finish setting up" : "",
          action: () => tab.open("HomeSavesPage.qml"),
          panel: { title: "Saves",
                   about: "Store games sync with their store's cloud and emulated games with RomM. "
                        + "Games no store keeps saves for can back up to a computer at home.",
                   facts: [{ label: "Home server", value: homeSaves.on ? homeSaves.user + "@" + homeSaves.host
                                                        : homeSaves.host && !homeSaves.hostKey ? "Not finished: needs your password once"
                                                        : homeSaves.host ? "Off" : "Not set up",
                             tone: homeSaves.on ? "good" : homeSaves.host && !homeSaves.hostKey ? "warn" : "" }] } },
        Ui.hardwareProfile === "bc250"
            ? { text: "BC-250 Hardware", icon: "sparkle",
                detail: bc250.sensors && bc250.sensors.cpuTempC != null ? Format.temperature(bc250.sensors.cpuTempC) : "",
                action: () => tab.open("Bc250TuningPage.qml"),
                panel: { title: "BC-250 Hardware",
                         about: "Unlock more graphics power, tune speeds and cooling, and choose how much memory games get for graphics. Every change is tested, and one reset puts it back.",
                         facts: [
                             { label: "Graphics cores", value: (bc250.cu ? bc250.cu.activeCus : 24) + " of 40" },
                             { label: qsTr("Processor temperature"), value: bc250.sensors && bc250.sensors.cpuTempC != null ? Format.temperature(bc250.sensors.cpuTempC) : "—" },
                             { label: "Fan", value: ((p) => p.charAt(0).toUpperCase() + p.slice(1))(bc250.fan && bc250.fan.preset ? bc250.fan.preset : "balanced")
                                                    + (bc250.sensors && bc250.sensors.fanRpm != null ? ", " + bc250.sensors.fanRpm + " RPM" : "") },
                         ] } } : null,
        { text: "Updates", icon: "download",
          detail: Boot.bootedSnapshot >= 0 ? qsTr("Running from Snapshot #%1").arg(Format.number(Boot.bootedSnapshot))
                  : (tab.updates.run || {}).state === "running" ? "Updating…"
                  : tab.updates.restart ? "Restart to finish"
                  : tab.updates.systemAvailable ? "Update available" : "",
          action: () => tab.open("UpdatesPage.qml"),
          panel: { title: "Updates",
                   about: Boot.bootedSnapshot >= 0
                        ? qsTr("Running from Snapshot #%1. Restore it permanently or return to the main system before updating.").arg(Format.number(Boot.bootedSnapshot))
                        : "Games, ports, apps and Proton update by themselves when nothing is playing. "
                        + "Updates to the system itself wait for you.",
                   facts: [
                       { label: qsTr("Mudos"),
                         value: tab.updates.release
                                ? qsTr("%1 → %2").arg((tab.updates.installed || {}).tag || ((tab.updates.installed || {}).commit || "").slice(0, 7) || "—").arg(tab.updates.release.tag)
                                : ((tab.updates.installed || {}).tag || ((tab.updates.installed || {}).commit || "").slice(0, 7) || "—"),
                         tone: tab.updates.release ? "warn"
                               : tab.updates.checked && !tab.updates.checking && !tab.updates.unavailable && !tab.updates.error ? "good" : "" },
                       { label: qsTr("System"),
                         value: tab.updates.checking ? qsTr("Checking…")
                                : tab.updates.packages
                                  ? (tab.updates.packages === 1 ? qsTr("1 package") : qsTr("%1 packages").arg(Format.number(tab.updates.packages)))
                                  : tab.updates.error ? qsTr("Couldn’t check")
                                  : tab.updates.unavailable ? qsTr("Unavailable")
                                  : tab.updates.checked ? qsTr("Up to date") : qsTr("Not checked yet"),
                         tone: tab.updates.packages ? "warn" : tab.updates.error ? "bad"
                               : tab.updates.checked && !tab.updates.checking && !tab.updates.unavailable ? "good" : "" },
                   ] } },
        { text: "Time zone", icon: "about",
          detail: tab.timezone.zone ? tab.timezone.zone.split("/").pop().replace(/_/g, " ") : "UTC",
          pending: !tab.known.timezone,
          action: () => tab.open("TimeZonePage.qml"),
          panel: { title: "Time zone",
                   about: "The console's clock follows it: the time on Home, in saves and in games.",
                   facts: [{ label: "Now", value: tab.timezone.zone ? tab.timezone.zone.replace(/_/g, " ") : "Not set (UTC)",
                             tone: tab.timezone.chosen ? "good" : "" }] } },
        { text: qsTr("Language and region"), icon: "about",
          detail: Regional.formatId ? Regional.formatLabel : qsTr("System default"),
          action: () => tab.open("RegionalPage.qml"),
          panel: { title: qsTr("Language and region"),
                   about: qsTr("Choose how the console shows dates, times, numbers and temperatures.") } },
        { text: "Reset", icon: "power",
          action: () => tab.open("ResetPage.qml"),
          panel: { title: "Reset",
                   about: "Reset Mudos (settings back to the start, setup again; games, saves and sign-ins stay), "
                        + "or a factory restore (everything of yours erased)." } },
        { text: "Remote access", icon: "tools",
          detail: tab.remote.enabled ? "On" : "",
          action: () => tab.open("RemoteAccessPage.qml"),
          panel: { title: "Remote access",
                   about: "Sign in to the console over SSH from a computer at home, and save its logs, "
                        + "to look into a problem. Off until you turn it on.",
                   facts: [{ label: "Status", value: tab.remote.enabled ? "On" : "Off", tone: tab.remote.enabled ? "good" : "" }] } },
        { text: qsTr("Display & sleep"), icon: "moon",
          detail: tab.shell && tab.shell.idle ? (tab.shell.idle.offMinutes ? qsTr("Off after %1 min").arg(Format.number(tab.shell.idle.offMinutes)) : qsTr("Always on")) : "",
          action: () => tab.open("DisplaySleepPage.qml"),
          panel: { title: qsTr("Display & sleep"),
                   about: qsTr("How long the console waits, with nothing pressed, before it dims the display, turns it off and sleeps."),
                   facts: tab.shell && tab.shell.idle ? [
                       { label: qsTr("Dim"), value: tab.shell.idle.dimMinutes ? qsTr("%1 min").arg(Format.number(tab.shell.idle.dimMinutes)) : qsTr("Never") },
                       { label: qsTr("Display off"), value: tab.shell.idle.offMinutes ? qsTr("%1 min").arg(Format.number(tab.shell.idle.offMinutes)) : qsTr("Never") },
                       { label: qsTr("Sleep"), value: tab.shell.idle.sleepMinutes ? qsTr("%1 min").arg(Format.number(tab.shell.idle.sleepMinutes)) : qsTr("Never") },
                   ] : [] } },
        { text: "Power", icon: "power",
          action: () => tab.shell.openPowerMenu(),
          panel: { title: "Power", about: tab.shell && tab.shell.canSuspend ? "Sleep, restart or turn off the console."
                                                                             : "Restart or turn off the console.",
                   note: "Holding the Guide button opens this from anywhere, also during a game." } },
        { text: "About this console", icon: "about",
          action: () => tab.open("AboutPage.qml"),
          panel: { title: "About this console",
                   facts: [
                       { label: "Software", value: "Mudos " + Qt.application.version },
                       { label: "Profile", value: Ui.hardwareProfile.toUpperCase() },
                       { label: "Console service", value: Backend.connected ? "Running" : "Not running",
                         tone: Backend.connected ? "good" : "bad" },
                   ] } },
    ].filter(x => x)

    // The menu has two levels: the sections (Console, Tools, Accounts &
    // Cloud, Look, Advanced), and, opened with A, that section's settings;
    // B goes back up. (`items` stays flat for the layouts that draw their
    // own list.)
    function row(text) { return tab.items.find(r => r.text === text) }
    readonly property var advancedRows: ["Windows Game Compatibility Settings", "Artwork & Game Info", "BC-250 Hardware", "Remote access", "Reset"]
                                        .map(t => row(t)).filter(x => x)
    readonly property var sections: [
        { key: "console", text: qsTr("Console"), icon: "power",
          about: qsTr("The network, controllers, storage, updates, the time, the screen and power."),
          rows: [row("Network & Wi-Fi"), row("Controllers"), row("Storage"), row("Updates"), row("Time zone"), row(qsTr("Display & sleep")), row("Power"), row("About this console")] },
        { key: "tools", text: qsTr("Tools"), icon: "tools",
          about: qsTr("Frame generation, files from other devices, and downloads."),
          rows: tab.toolItems },
        { key: "accounts", text: qsTr("Accounts & Cloud"), icon: "key",
          about: qsTr("The stores and services you sign in to, saves kept in the cloud, and streaming."),
          rows: [row("Accounts"), row("Saves"), row("Streaming")] },
        { key: "look", text: qsTr("Look"), icon: "palette",
          about: qsTr("The theme, and what the performance overlay shows during play."),
          rows: [row("Appearance"), row("Performance overlay")] },
        { key: "advanced", text: qsTr("Advanced"), icon: "tools",
          about: qsTr("Settings most people never need: Mudos chooses well by itself."),
          rows: tab.advancedRows },
    ].map(g => Object.assign({}, g, { rows: (g.rows || []).filter(x => x) })).filter(g => g.rows.length > 0)
    property string group: ""          // "" for the sections, else the open one's key
    property int groupAt: 0            // the section to come back to
    readonly property var openSection: sections.find(g => g.key === group) || null
    function enter(i) {
        groupAt = i
        group = sections[i].key
        Qt.callLater(() => { menu.currentIndex = 1 })   // the first setting, under its heading
    }
    function back() {
        group = ""
        Qt.callLater(() => { menu.currentIndex = groupAt })
    }
    // The first few of a section's settings, as many whole names as fit its row.
    function firstRows(rows) {
        let words = rows[0].text, i = 1
        while (i < Math.min(3, rows.length) && (words + rows[i].text).length < 57) words += ", " + rows[i++].text
        return words + (i < rows.length ? "…" : "")
    }
    readonly property var grouped: openSection
        ? [{ heading: openSection.text }].concat(openSection.rows)
        : sections.map((g, i) => ({
              text: g.text, icon: g.icon,
              subtitle: tab.firstRows(g.rows),
              action: () => tab.enter(i),
              panel: { title: g.text, about: g.about,
                       facts: g.rows.map(r => ({ label: r.text, value: r.detail || "", pending: !!r.pending })) } }))

    Text {
        visible: tab.showTitle
        x: tab.side
        y: tab.topInset
        text: "System"
        color: Theme.text
        font.family: Theme.displayFont
        font.capitalization: Theme.displayCaps
        font.letterSpacing: Theme.displaySpacing
        font.pixelSize: Theme.textTitle
        font.weight: Font.DemiBold
    }
    MenuList {
        id: menu
        focus: true
        x: tab.side
        y: tab.topInset + (tab.showTitle ? 90 : 0)
        // Narrower where the layout leaves less room (Blades), so the panel keeps some.
        width: Math.min(Theme.hubListWidth, Math.round((tab.width - 2 * tab.side - 48) * 0.6))
        rowHeight: 88
        height: parent.height - y - 150
        items: tab.grouped
        Keys.onEscapePressed: (event) => {
            if (tab.group !== "") { tab.back(); event.accepted = true }
            else event.accepted = false
        }
    }
    DetailPanel {
        id: panel
        anchors { left: menu.right; leftMargin: 48; right: parent.right; rightMargin: tab.side; top: menu.top }
        // As tall as what it says, at least as tall as the list, never past the hints.
        maxHeight: parent.height - menu.y - 150
        height: Math.min(maxHeight, Math.max(implicitHeight, menu.contentHeight))
        detail: (tab.grouped[menu.currentIndex] || {}).panel || {}
    }
    HintBar {
        pill: tab.footer <= 0
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin
                  rightMargin: tab.footer > 0 ? 6 : Theme.margin; bottomMargin: tab.footer > 0 ? (tab.footer - height) / 2 : 48 }
        hints: tab.hints
        docked: !tab.ownHints
    }
}
