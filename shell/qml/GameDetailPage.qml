import QtQuick
import Mudos
import "layouts/xmb" as Xmb

// One game. Its art with its name, the facts that matter and what can be done
// with it in one row of buttons; under that, a press down, its achievements
// and everything else there is to know. The page moves up as a whole.
FocusScope {
    id: page
    property var shell
    readonly property string zone: "installed"
    readonly property bool wholeScreen: true
    property string gameId: ""
    property var game: Backend.games.get(gameId)
    // Its own download, or a native version's being installed for it (that
    // job also fetches the game: one download, shown here as the game's).
    readonly property var job: shell.jobFor(gameId)
                               || ((game && game.ports) || []).map(id => shell.jobFor(id)).find(j => !!j)
                               || ports.map(p => shell.jobFor(p.gameId)).find(j => !!j)
                               || clients.map(c => shell.jobFor("client:" + c.id + ":" + gameId)).find(j => !!j) || null
    // Its paused download: Play's row resumes it.
    readonly property var pausedJob: job ? null : Backend.jobs.find(j => j.gameId === gameId && j.state === "paused") || null
    // Community clients for it (ReSkate, Northstar): [{id, name, summary,
    // installed, enabled, replacesVanilla, layout, notes, version}].
    readonly property var clients: (game && game.communityClients) || []
    readonly property var activeClient: clients.find(c => c.enabled) || null
    // Its own client cannot run here (EA Javelin) but a community client plays it.
    readonly property bool rescued: !!(game && game.vanillaUnsupported)
    function clientCall(method, c, done) {
        Busy.run("version:" + gameId, method === "clients.install" ? qsTr("Starting the download…") : qsTr("Removing %1…").arg(c.name),
                 method, { gameId: gameId, client: c.id }, done,
                 { failed: error => shell.notice(qsTr("%1 for %2").arg(c.name).arg(game.title), error) })
    }
    readonly property bool running: shell.runningId === gameId

    Connections {
        target: Backend.games
        function onGameChanged(id) {
            if (id !== page.gameId) return
            page.game = Backend.games.get(page.gameId)
            if (page.followPartnerInstall()) page.loadDetails()
        }
    }
    function followPartnerInstall() {
        if (!game || !game.partnerGameId) return false
        const installed = Backend.games.get(game.partnerGameId)
        if (!installed.id) return false
        gameId = installed.id
        game = installed
        return true
    }
    Component.onCompleted: {
        followPartnerInstall()
        front.forceActiveFocus()
        loadDetails()
    }
    function loadDetails() {
        loadFrameGen()
        loadPerfOverlay()
        loadGamepadMode()
        loadPorts()
        loadBuilds()
        loadStorage()
        loadCompat()
        loadAchievements()
        loadSaves()
        loadMedia()
    }
    // Screenshots for About this game (store.media, fetched as the page opens).
    property var shots: []
    property string trailer: ""
    function loadMedia() {
        Backend.call("store.media", { gameId: gameId }, (r, err) => { if (!err && r) { page.shots = r.screenshots || []; page.trailer = r.trailer || "" } })
    }
    // The description on the page: whole sentences only (F22); the rest is
    // in About this game.
    readonly property string fullText: (game && game.description || "").replace(/\s+/g, " ").trim()
        .replace(/^["\u201c]([^"\u201c\u201d]*)["\u201d]$/, "$1")     // a store's own text wrapped in quotes
    readonly property string shortText: Format.sentences(fullText, 700)
    function openAbout() {
        shell.push(Qt.resolvedUrl("GameAboutPage.qml"), { shell: shell, game: page.game, shots: page.shots, trailer: page.trailer })
    }
    property var perfGame: null
    function loadPerfOverlay() {
        Backend.call("perfoverlay.game", { gameId: gameId }, (r, err) => { if (!err) page.perfGame = r })
    }
    property var gamepadGame: null
    function loadGamepadMode() {
        Backend.call("gamepad.game", { gameId: gameId }, (r, err) => { if (!err) page.gamepadGame = r })
    }
    // Where its saves are kept (saves.status): Steam Cloud, Epic, GOG, RomM.
    property var saves: null
    // Whether each reply the menu waits on is in (its row says Checking… till then).
    property bool savesIn: false
    property bool achievementsIn: false
    property bool portsIn: false
    function loadSaves() {
        Backend.call("saves.status", { gameId: gameId }, (r, err) => { if (!err) page.saves = r; page.savesIn = true })
    }
    function savesLine(s) {
        if (s.state === "conflict" && s.automatic)
            return qsTr("Save conflict · resolve in %1").arg(Format.providerName(s.service))
        if (s.state === "conflict")
            return qsTr("Save conflict · changed here and on %1").arg(s.serviceName)
        if (s.state === "error")
            return s.message ? qsTr("Sync failed · %1").arg(s.message) : qsTr("Sync failed")
        if (s.state === "syncing")
            return qsTr("Syncing with %1…").arg(s.serviceName)
        if (s.state === "empty")
            return qsTr("No cloud saves yet")
        if (s.state === "unsynced")
            return s.message || qsTr("Pending upload to %1").arg(s.serviceName)
        if (s.state === "synced") {
            const parts = []
            if (s.syncedAt) parts.push(Format.ago(s.syncedAt))
            if (s.files > 0)
                parts.push(s.files === 1 ? qsTr("1 file") : qsTr("%1 files").arg(Format.number(s.files)))
            return parts.length ? qsTr("Synced · %1").arg(parts.join(" · ")) : qsTr("Synced with %1").arg(s.serviceName)
        }
        return qsTr("No cloud saves yet")
    }
    // Synced only when the daemon confirms state === "synced".
    readonly property string savesState: !saves || Busy.text("saves:" + gameId) !== "" || saves.state === "syncing" ? "syncing"
        : saves.state === "synced" ? "synced" : "unsynced"
    function openSaves() {
        const s = page.saves, g = page.game
        const sync = () => Busy.run("saves:" + g.id, qsTr("Syncing saves…"), "saves.sync", { gameId: g.id }, r => {
            page.saves = r; shell.toast(page.savesLine(r), r.state === "synced" ? "good" : "info")
        }, { limit: 180000 })
        const resolve = (keep) => Busy.run("saves:" + g.id, qsTr("Syncing saves…"), "saves.resolve", { gameId: g.id, keep: keep }, r => {
            page.saves = r; shell.toast("Saves synced", "good")
        }, { limit: 180000 })
        savesSheet.title = qsTr("Cloud saves")
        savesSheet.note = page.savesLine(s)
        savesSheet.rows = s.automatic ? [{ label: qsTr("Managed by %1").arg(Format.providerName(s.service)),
                                          value: qsTr("As each game starts and ends"), enabled: false }]
        : s.state === "conflict" ? [
            { label: qsTr("Keep this console's saves"), value: qsTr("Replaces saves in %1").arg(s.serviceName),
              action: () => resolve("local") },
            { label: qsTr("Use saves from %1").arg(s.serviceName), value: qsTr("This console's kept aside"),
              action: () => resolve("cloud") }]
        : [{ label: qsTr("Sync now"), value: qsTr("Both ways"), action: sync }]
        savesSheet.show()
    }
    // Its achievements, where it has them (achievements.forGame): progress
    // here, every one on AchievementsPage.
    property var achievements: null
    function loadAchievements() {
        Backend.call("achievements.forGame", { gameId: gameId }, (r, err) => { if (!err) page.achievements = r; page.achievementsIn = true })
    }
    // PC ports and recompilations that play this game: [{slug, project, how,
    // gameId (the port's), installed}]. They are only ever shown here.
    property var ports: []
    function loadPorts() {
        Backend.call("ports.forGame", { gameId: gameId }, (r, err) => { if (!err) page.ports = r || []; page.portsIn = true })
    }
    property var storageInfo: ({ drives: [] })
    function loadStorage() {
        Backend.call("storage.list", {}, (r, err) => { if (!err && r) page.storageInfo = r })
    }
    function loadCompat() {
        if (!page.game || !(page.game.compat && page.game.compat.label))
            Backend.call("compat.forGame", { gameId: gameId }, () => {})
    }
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method === "job.changed" && params.state === "done" && (params.gameId || "").startsWith("ports:"))
                page.loadPorts()
            if (method === "job.changed" && params.state === "done" && params.kind === "move")
                page.loadStorage()
            if (method === "storage.changed" && params)
                page.storageInfo = params
            if (method === "saves.changed" && params.gameId === page.gameId)
                page.saves = params
            if (method === "achievements.changed" && params.gameId === page.gameId)
                page.achievements = Object.assign({}, page.achievements || {}, params)
            if (method === "perfoverlay.changed")     // (from the Guide, or Settings)
                page.loadPerfOverlay()
            if (method === "gamepad.changed")
                page.loadGamepadMode()
        }
    }
    readonly property bool emulated: ["romm", "emulation"].includes((game || {}).provider)
    // Installed itself, not only through a port.
    readonly property bool hasOwnInstall: !!game && !!game.installedOwn
    // The game's own files are at hand: installed, on the console, or in RomM.
    readonly property bool filesReady: hasOwnInstall || emulated
    function portName(id) { const p = ports.find(p => p.gameId === id); return p ? p.project : "" }
    // How Play starts it now: a port's name, or "" for the game itself.
    readonly property string playingWith: (game || {}).playVia ? portName(game.playVia) : ""
    // Frame generation for this game: default (the console setting), on or off.
    property var frameGen: null
    function loadFrameGen() {
        Backend.call("framegen.game", { gameId: gameId }, (r, err) => { if (!err) page.frameGen = r })
    }

    Keys.onPressed: (event) => {
        if (Buttons.is(event, Buttons.b)) { shell.pop(); event.accepted = true }
        // More from anywhere on the page: launch options, artwork, moving it.
        else if (Buttons.is(event, Buttons.y) && game && game.id) { page.openMore(); event.accepted = true }
        else if (event.key === Qt.Key_Down && blocky) { if (!event.isAutoRepeat) Sounds.play("edge"); event.accepted = true }
        else if (event.key === Qt.Key_Down && !lower) { page.goLower(); event.accepted = true }
    }

    // What the game can do: first the one thing to do with it now (Play,
    // Install: larger), then the rest, always in the same order. What does not
    // apply to this game is left out, not greyed. The variable lists (ports, community clients) are behind Other versions.
    readonly property var actionItems: {
        const g = game
        if (!g || !g.id) return []
        const items = []
        const grey = (text, why) => ({ key: "main", icon: "play", text: text, subtitle: why, enabled: false })

        // 1. What to do with it now.
        const launcher = g.partnerLauncher ? Format.providerName(g.partnerLauncher) : ""
        const partnerProv = g.partnerLauncher ? Backend.providers.find(p => p.id === g.partnerLauncher) : null
        if (running) {
            items.push({ key: "main", icon: "play", text: qsTr("Resume"), action: () => shell.resumeGame() })
        } else if (job) {
            const part = job.progress >= 0 ? qsTr("%1%").arg(Format.number(job.progress * 100)) : ""
            items.push(job.kind === "install"
                       ? { key: "main", icon: "pause", text: qsTr("Pause download"), subtitle: Format.timeLeft(job) || job.stage, detail: part,
                           busy: Busy.text("job:" + job.id), action: () => shell.pauseDownload(confirm, job) }
                       : { key: "main", text: job.stage || qsTr("Working…"), detail: part, enabled: false })
        } else if (page.pausedJob) {
            items.push({ key: "main", icon: "download", text: qsTr("Resume download"),
                         subtitle: pausedJob.downloaded > 0 && pausedJob.resumable !== false ? qsTr("%1 kept").arg(Format.bytes(pausedJob.downloaded)) : "",
                         busy: Busy.text("job:" + pausedJob.id), action: () => shell.pauseDownload(confirm, pausedJob) })
        } else if (g.unsupported) {
            items.push(grey(qsTr("Play"), qsTr("Cannot run on this console")))
        } else if (g.installed && page.rescued && !page.activeClient) {
            // The original cannot start here: a community client first.
            items.push({ key: "main", icon: "play", text: qsTr("Play"), subtitle: qsTr("Choose a community client first"),
                         action: () => page.openVersions() })
        } else if (g.installed) {
            items.push({ key: "main", icon: "play", text: qsTr("Play"), subtitle: page.activeClient ? qsTr("With %1").arg(page.activeClient.name)
                                                 : page.playingWith ? qsTr("With %1").arg(page.playingWith)
                                                 : page.clients.concat(page.ports).some(c => c.installed) ? Format.originalName(g) : "", action: () => shell.launch(g.id) })
        } else if (g.partnerLauncher && (g.partnerAccountFlow || g.partnerNativeInstall || g.partnerGuidedInstall)
                   && g.partnerAccountSignedIn && !g.partnerXboxLinked && partnerProv && partnerProv.xboxLink) {
            // Installing needs the Xbox account linked: that first.
            items.push({ key: "main", text: qsTr("Link Xbox account"),
                         subtitle: qsTr("Connect Xbox to %1 for Game Pass access").arg(launcher),
                         action: () => shell.openXboxLinkPage(partnerProv, null) })
        } else if (g.partnerLauncher && g.partnerLinkUrl && !(g.partnerAccountFlow || g.partnerNativeInstall || g.partnerGuidedInstall)
                   && !g.partnerReady) {
            items.push({ key: "main", text: qsTr("Link Xbox account"),
                         subtitle: qsTr("Connect Xbox to %1 for Game Pass access").arg(launcher),
                         action: () => shell.openPartnerLinkPage(g.partnerLauncher, launcher, g.partnerLinkUrl, null) })
        } else if (g.partnerLauncher) {
            const flow = g.partnerAccountFlow || g.partnerNativeInstall || g.partnerGuidedInstall
            items.push({ key: "main", icon: "download", text: qsTr("Install"),
                         subtitle: flow ? (!g.partnerAccountSignedIn ? qsTr("Sign in to %1 to install").arg(launcher)
                                           : !g.partnerXboxLinked ? qsTr("Link Xbox account to %1").arg(launcher)
                                           : !g.partnerClientReady ? qsTr("Finish %1 runtime sign-in").arg(launcher)
                                           : g.partnerNativeInstall ? qsTr("Downloads in Mudos, %1").arg(launcher)
                                           : qsTr("Installs with %1").arg(launcher))
                                        : (!g.partnerReady ? qsTr("Sets up %1 & installs via Game Pass").arg(launcher)
                                           : g.partnerNeedsSetup ? qsTr("Opens %1. Link Xbox account").arg(launcher)
                                           : qsTr("Opens %1 to install").arg(launcher)),
                         detail: flow ? Format.bytes(g.downloadSize) : "",
                         busy: shell.installBusy(g.id), action: () => shell.installPartner(g.id) })
        } else {
            items.push({ key: "main", icon: "download", text: qsTr("Install"), detail: Format.bytes(g.downloadSize), busy: shell.installBusy(g.id),
                         action: () => shell.install(g.id) })
        }

        // 2. Other versions: native ports and community clients.
        const versions = page.versionRows()
        if (versions.length && !running && !job)
            items.push({ key: "versions", icon: "versions", text: qsTr("Change version"),
                         subtitle: page.versionsLine(), busy: Busy.text("version:" + g.id),
                         action: () => page.openVersions() })

        // 3. Mods.
        if (g.supportsMods && !running && !g.unsupported)
            items.push({ key: "mods", icon: "tools", text: qsTr("Mods"), action: () => Theme.panes ? page.openScreens("mods") : shell.push(Qt.resolvedUrl("ModsPage.qml"), {
                             shell: shell, gameId: g.id, gameTitle: g.title }) })

        // 4. Cloud saves.
        const sv = page.saves
        if (sv && sv.supported && (g.installed || sv.syncedAt))
            items.push({ key: "saves", icon: "cloud-" + (page.savesState === "syncing" ? "syncing" : page.savesState),
                         text: page.savesState === "syncing" ? qsTr("Syncing saves")
                             : sv.state === "conflict" ? qsTr("Save conflict")
                             : sv.state === "error" ? qsTr("Sync failed")
                             : sv.state === "empty" ? qsTr("No cloud saves yet")
                             : sv.state === "unsynced" ? qsTr("Pending upload")
                             : page.savesState === "synced" ? qsTr("Saves synced")
                             : qsTr("No cloud saves yet"),
                         subtitle: page.savesLine(sv),
                         action: () => page.openSaves() })

        // Its other screens, one by one where there is room for them all.
        if (page.unnested) items.push(...page.screenRows())

        // 5. Uninstall (Quit game while it runs, Cancel while it downloads).
        if (running)
            items.push({ key: "remove", text: qsTr("Quit game"), danger: true,
                         action: () => confirm.ask(qsTr("Quit %1?").arg(g.title), qsTr("Anything you have not saved in the game is lost."),
                                                   qsTr("Quit game"), () => shell.quitGame()) })
        else if (job || page.pausedJob) {
            const waiting = job || page.pausedJob
            items.push(waiting.kind === "install"
                       ? { key: "remove", text: qsTr("Cancel download"), danger: true, busy: Busy.text("job:" + waiting.id),
                           action: () => shell.cancelDownload(confirm, waiting) }
                       : { key: "remove", text: waiting.kind === "uninstall" ? qsTr("Cancel uninstall")
                                 : waiting.kind === "move" ? qsTr("Cancel move") : qsTr("Cancel"), danger: true, busy: Busy.text("job:" + waiting.id),
                           action: () => shell.cancelDownload(confirm, waiting) })
        }
        else if (page.canUninstall)
            items.push({ key: "remove", icon: "trash", text: qsTr("Uninstall"), danger: true, busy: Busy.text("uninstall:" + g.id),
                         action: () => page.askUninstall(uninstalls) })

        // 6. Everything else.
        if (!page.unnested) items.push({ key: "more", button: Theme.panes ? "" : "y", text: qsTr("More..."), busy: Busy.text("more:" + g.id), action: () => page.openMore() })
        return items
    }

    // ---- its versions: the game itself, native versions, community clients ----
    // The game's own builds, where its store has more than one: {builds, current}.
    property var builds: ({ builds: [], current: "" })
    readonly property bool hasBuilds: builds.builds.length > 1
    function loadBuilds() {
        if (game && game.id && ["steam", "gog"].includes(game.provider) && !game.unsupported)
            Backend.call("library.builds", { gameId: gameId }, (r, err) => { if (!err && r) page.builds = r })
    }
    onHasOwnInstallChanged: loadBuilds()
    readonly property string usedVersion: !game ? "" : game.playVia || (activeClient ? "client:" + activeClient.id : !hasOwnInstall ? "" : hasBuilds ? "game:" + builds.current : "game")
    function versionsLine() {
        const g = game, at = usedVersion
        return at.startsWith("game:") ? Format.buildName(g, builds.current) : at === "game" || !at ? Format.originalName(g) : at.startsWith("client:") ? page.activeClient.name : page.playingWith
    }
    // One flat list, those not installed too: A plays with it from now on,
    // installing it first if need be. What can't run here says why.
    function versionRows() {
        const g = game
        if (!g || !g.id || g.unsupported || g.partnerLauncher || !page.ports.length && !page.clients.length && !page.hasBuilds) return []
        const run = (method, params, done) => Busy.run("version:" + g.id, qsTr("Changing the version…"), method, Object.assign({ gameId: g.id }, params), done || null,
                                                       { failed: error => shell.notice(g.title, error) })
        const size = n => n > 0 ? qsTr("Not installed, %1").arg(Format.bytes(n)) : qsTr("Not installed")
        const row = (key, name, installed, bytes, why, use) => ({
            key: key, label: name, inUse: usedVersion === key, enabled: !why, subtitle: why || "",
            detail: usedVersion === key ? qsTr("In use") : installed ? "" : size(bytes),
            action: () => { if (usedVersion !== key) use() } })
        const plain = then => {       // the game itself, with no client in it
            const on = page.activeClient
            const own = () => page.ports.some(p => p.installed) ? run("library.setPlayWith", { via: "game" }, then) : then ? then() : 0
            if (on && !page.rescued) run("clients.setEnabled", { client: on.id, enabled: false }, own); else own()
        }
        const why = page.rescued ? g.vanillaUnsupported : ""
        // Its store's own builds, each by name; one replaces the other.
        const own = !page.hasBuilds
            ? [row("game", Format.originalName(g), page.hasOwnInstall, g.downloadSize, why, () => plain(page.hasOwnInstall ? null : () => shell.installGame(g.id)))]
            : page.builds.builds.map(b => {
                const here = page.hasOwnInstall && page.builds.current === b
                return row("game:" + b, Format.buildName(g, b), here, 0, why, () => {
                    if (here) plain(null)
                    else if (!page.hasOwnInstall) plain(() => shell.installBuild(g.id, b))
                    else confirm.ask(qsTr("Change to the %1?").arg(Format.buildName(g, b)), qsTr("The installed version is removed, then this one downloads. Saved games stay, but the two versions may not share them."),
                                     qsTr("Change"), () => plain(() => shell.installBuild(g.id, b)))
                })
            })
        return own
            // Built on the game's own files, which come with it in the one download.
            .concat(page.ports.map(p => row(p.gameId, p.project, p.installed, 0, p.installed ? "" : p.noBuild,
                                            () => p.installed ? run("library.setPlayWith", { via: p.gameId }) : shell.installPort(g.id, p.slug))))
            .concat(page.clients.map(c => {
                const needs = !c.installed && c.layout === "overlay" && !page.hasOwnInstall
                return row("client:" + c.id, c.name, c.installed, 0, needs ? qsTr("Install %1 first: %2 goes into its folder").arg(g.title).arg(c.name) : "", () => {
                    if (!c.installed) { page.clientCall("clients.install", c, () => shell.toast(qsTr("Added to downloads"), "info", shell.gameImage(g.id))); return }
                    run("clients.setEnabled", { client: c.id, enabled: true }, () => { if (page.ports.some(p => p.installed)) run("library.setPlayWith", { via: "game" }) })
                })
            }))
            .concat(!page.canUninstall ? [] : [{ key: "uninstall", label: qsTr("Uninstall"), danger: true, action: () => page.askUninstall(uninstalls) }])
    }
    function openVersions() {
        versionsSheet.title = qsTr("Change version")
        versionsSheet.rows = versionRows()
        versionsSheet.show()
    }

    // ---- what its own screens ask of it (GameManagePage) ----------------------
    readonly property real moveNeeds: (game && game.installSize || 0) + 128 * 1024 * 1024
    readonly property var otherDrives: {
        const g = game || {}
        if (!g.installed || !hasOwnInstall || g.canMove === false || g.driveDisconnected || g.managedInstall) return []
        return ((storageInfo || {}).drives || []).filter(d => d.ready && d.id !== (g.storageId || "internal"))
    }
    function moveGame(id, ask) {
        const g = game, dest = otherDrives.find(d => d.id === id)
        if (!dest) return
        const size = g.installSize || 0
        const from = g.storageName || qsTr("Internal storage")
        const body = (size > 0
            ? qsTr("Moves %1 from %2 to %3.").arg(Format.bytes(size)).arg(from).arg(dest.name)
            : qsTr("Moves this game from %1 to %2.").arg(from).arg(dest.name))
            + (size > 0 && dest.free ? " " + qsTr("About %1 will remain free on %2.").arg(Format.bytes(Math.max(0, dest.free - size))).arg(dest.name) : "")
            + " " + qsTr("The original copy is only removed after the copy finishes safely.")
        ask.ask(qsTr("Move %1 to %2?").arg(g.title).arg(dest.name), body, qsTr("Move"),
                () => Busy.run("move:" + g.id, qsTr("Starting the move…"), "storage.moveGame",
                               { gameId: g.id, targetStorageId: id },
                               () => shell.toast(qsTr("Moving %1 to %2…").arg(g.title).arg(dest.name), "info")))
    }
    readonly property bool canUninstall: !!game && !!game.installed && !running && !job && !pausedJob
        && (hasOwnInstall || !!(game.ports && game.ports.length > 0)) && !game.managedInstall && !game.driveDisconnected
    function askUninstall(sheet) { sheet.ask(game) }
    // Blades and the cross list all there is to do with a game: no More.
    readonly property bool unnested: Theme.bladed || Theme.crossed
    function screenRows() {
        const g = game, row = (key, icon, text, action, about) => ({ key: key, icon: icon, text: text, subtitle: about || "", action: action })
        const part = at => Theme.panes ? page.openScreens(at) : shell.push(Qt.resolvedUrl("GameManagePage.qml"), { shell: shell, owner: page, part: at, gameId: g.id, gameTitle: g.title || "" })
        const won = page.achievements
        return [won && won.supported ? row("achievements", "trophy", qsTr("Achievements"), () => page.openAchievements(),
                                           won.total > 0 ? qsTr("%1 of %2").arg(Format.number(won.unlocked)).arg(Format.number(won.total)) : "") : null,
                row("launch", "tools", qsTr("Launch options"), () => Theme.panes ? page.openScreens("launch") : shell.push(Qt.resolvedUrl("GameLaunchOptionsPage.qml"),
                    { shell: shell, gameId: g.id, gameTitle: g.title || "", provider: g.provider || "", platform: g.platform || "" })),
                row("performance", "speed", qsTr("Performance"), () => part("performance")),
                row("controls", "gamepad", qsTr("Controls"), () => part("controls")),
                row("artwork", "picture", qsTr("Artwork"), () => Theme.panes ? page.openScreens("artwork") : shell.push(Qt.resolvedUrl("ArtworkPage.qml"), { shell: shell, gameId: g.id })),
                row("manage", "gear", qsTr("Manage game"), () => part("manage"))].filter(r => r)
    }
    // Hard-edged, its own screens: open on one of them.
    function openScreens(at) { shell.push(Qt.resolvedUrl("GameScreens.qml"), { shell: shell, owner: page, at: at || "manage" }) }

    function openMore() {
        if (Theme.panes) { openScreens(); return }
        const g = game
        // One of its choices, sent: the "More" button it came from says so.
        const change = (text, method, params, done) => Busy.run("more:" + g.id, text, method, Object.assign({ gameId: g.id }, params), done)
        const moveRows = !page.otherDrives.length ? [] : [{
            label: qsTr("Move to another drive"),
            value: g.storageName || qsTr("Internal storage"),
            current: "",
            choices: page.otherDrives.map(d => {
                const fits = !d.free || d.free >= page.moveNeeds
                return {
                    value: d.id,
                    text: d.name,
                    enabled: fits,
                    subtitle: fits ? "" : qsTr("Not enough space (%1 free)").arg(Format.bytes(d.free || 0)),
                    detail: fits ? qsTr("%1 free").arg(Format.bytes(d.free || 0)) : ""
                }
            }),
            pick: id => page.moveGame(id, confirm)
        }]
            more.rows = [
            { label: g.favourite ? qsTr("Remove from favourites") : qsTr("Add to favourites"),
              action: () => change(g.favourite ? qsTr("Removing from favourites…") : qsTr("Adding to favourites…"),
                                   "library.setFavourite", { favourite: !g.favourite }, () => {
                  shell.toast(g.favourite ? "Removed from favourites" : "Added to favourites", "good", "", g.favourite ? "" : "favourite")
              }) }].concat(moveRows, [
            { label: qsTr("Launch options"),
              action: () => shell.push(Qt.resolvedUrl("GameLaunchOptionsPage.qml"), {
                  shell: shell, gameId: g.id, gameTitle: g.title || "",
                  provider: g.provider || "", platform: g.platform || ""
              }) },
            { label: qsTr("Change artwork"),
              action: () => shell.push(Qt.resolvedUrl("ArtworkPage.qml"), { shell: shell, gameId: g.id }) },
            { label: qsTr("Refresh artwork and details"),
              action: () => change(qsTr("Asking for its info…"), "metadata.refresh", {}, () => shell.toast("Looking up " + g.title + "…", "info")) },
            page.frameGen && page.frameGen.reason
            ? { label: qsTr("Post-processing"), value: qsTr("Not set up"),   // the Tools page says what is missing
                action: () => shell.push(Qt.resolvedUrl("FrameGenPage.qml"), { shell: shell }) }
            : { label: qsTr("Post-processing"),
              value: !page.frameGen ? "" : page.frameGen.enabled ? qsTr("On") : qsTr("Off"),
              current: page.frameGen && page.frameGen.enabled ? "on" : "off",
              // Per game only (B34). An emulator runs one frame per frame
              // shown: generated frames slow it down, so it says so.
              choices: [{ value: "off", text: qsTr("Off") },
                        { value: "on", text: qsTr("On"),
                          detail: page.frameGen && page.frameGen.emulated
                                  ? qsTr("Emulated games run slower with frame generation") : qsTr("Frame generation, scaling and shaders") }],
              pick: (v) => change(qsTr("Changing…"), "framegen.setGame", { mode: v }, r => {
                  page.frameGen = r; shell.toast(qsTr("Post-processing %1 for %2").arg(r.enabled ? qsTr("on") : qsTr("off")).arg(g.title), "good")
              }) },
            { label: qsTr("ReShade filters"),
              value: page.frameGen && page.frameGen.preset ? page.frameGen.preset.name : qsTr("Browse"),
              action: () => shell.push(Qt.resolvedUrl("ReShadePresetsPage.qml"), { shell: shell, gameId: g.id, gameTitle: g.title }) },
            { label: "Performance overlay",
              value: !page.perfGame ? ""
                     : page.perfGame.level === "default"
                       ? "Console default (" + shell.perfLevelName(page.perfGame.effective) + ")"
                       : shell.perfLevelName(page.perfGame.level),
              current: page.perfGame ? String(page.perfGame.level) : "default",
              choices: [
                  { value: "default", text: "Use console default", detail: qsTr("Set in System, Performance overlay") },
                  { value: "0", text: "Off" },
                  { value: "1", text: "FPS" },
                  { value: "2", text: "Compact" },
                  { value: "3", text: "Detailed" },
                  { value: "4", text: "Full" },
              ],
              pick: (v) => change(qsTr("Changing…"), "perfoverlay.setGame", { level: v === "default" ? "default" : parseInt(v) }, r => {
                  page.perfGame = r; shell.toast("Overlay for " + g.title + ": " + shell.perfLevelName(r.effective), "good")
              }) },
            { label: qsTr("Controller type"),
              value: (() => {
                  const gg = page.gamepadGame
                  if (!gg) return qsTr("Gamepad (default)")
                  if (gg.mode === "default") return qsTr("Recommended (%1)").arg(gg.profile.name)
                  if (gg.mode === "custom") {
                      if (gg.profile && gg.profile.name && gg.profile.name !== "Custom" && gg.profile.name !== "Custom gamepad")
                          return gg.profile.name
                      return (gg.customProfile && gg.customProfile.mode === "gamepad")
                             ? qsTr("Custom gamepad") : qsTr("Custom keyboard and mouse")
                  }
                  return gg.profile ? gg.profile.name : gg.mode
              })(),
              current: page.gamepadGame ? page.gamepadGame.mode : "default",
              choices: (() => {
                  const gg = page.gamepadGame
                  const hasCustomGamepad = !!(gg && gg.customProfile && gg.customProfile.mode === "gamepad")
                  const hasCustomKbm = !!(gg && gg.customProfile && gg.customProfile.mode === "kbm")
                  const list = [{ value: "default", text: qsTr("Recommended for this game") }]
                  const profs = (gg && gg.profiles) || (shell && shell.gamepadProfiles) || []
                  for (const p of profs)
                      list.push({ value: p.id, text: p.name, detail: p.builtin ? qsTr("Built-in") : qsTr("Custom profile") })
                  list.push({ value: "custom-gamepad", text: qsTr("Remap gamepad for this game…"),
                              detail: hasCustomGamepad ? qsTr("Edit remap") : qsTr("Buttons, triggers and sticks") })
                  list.push({ value: "custom-kbm", text: qsTr("Custom keyboard and mouse…"),
                              detail: hasCustomKbm ? qsTr("Edit remap") : qsTr("Configure") })
                  return list
              })(),
              pick: (v) => {
                  const gg = page.gamepadGame
                  if (v === "custom-gamepad") {
                      const hasCustomGamepad = !!(gg && gg.customProfile && gg.customProfile.mode === "gamepad")
                      shell.push(Qt.resolvedUrl("GameLayoutEditor.qml"), {
                          shell: shell,
                          gameId: g.id,
                          gameTitle: g.title || "",
                          section: "all",
                          initialProfile: hasCustomGamepad ? gg.customProfile : null,
                          onSaved: (r) => { page.gamepadGame = r },
                      })
                      return
                  }
                  if (v === "custom-kbm") {
                      const hasCustomKbm = !!(gg && gg.customProfile && gg.customProfile.mode === "kbm")
                      shell.push(Qt.resolvedUrl("GamepadProfileEditor.qml"), {
                          shell: shell,
                          gameId: g.id,
                          gameTitle: g.title || "",
                          initialProfile: hasCustomKbm ? gg.customProfile : null,
                          onSaved: (r) => { page.gamepadGame = r },
                      })
                      return
                  }
                  change(qsTr("Changing…"), "gamepad.setGame", { mode: v }, r => {
                      page.gamepadGame = r
                      shell.toast(qsTr("Controller type for %1: %2").arg(g.title).arg(r.profile ? r.profile.name : v), "good")
                  })
              } },
            { label: g.hidden ? qsTr("Stop hiding this game") : qsTr("Hide this game"),
              action: () => change(g.hidden ? qsTr("Showing it again…") : qsTr("Hiding it…"), "library.setHidden", { hidden: !g.hidden }, () => {
                  shell.toast(g.hidden ? qsTr("%1 is no longer hidden").arg(g.title)
                                            : qsTr("%1 is hidden. To bring it back, open Options, Show, Hidden games.").arg(g.title), "good")
              }) }],
            page.hasMore ? [{ label: qsTr("About this game"), action: () => page.openAbout() }] : [])
        more.show()
    }

    // Words for the top of the page: what to know before playing it.
    readonly property string notice: {
        const g = game || {}
        const launcher = Format.providerName(g.partnerLauncher || g.provider || "") || ""
        return g.unsupported ? qsTr("This game cannot run here. %1").arg(g.unsupported)
             : rescued ? g.vanillaUnsupported
             : g.warning ? g.warning
             : g.driveDisconnected ? qsTr("Its drive is not connected. Connect %1 to play.").arg(g.storageName || qsTr("the drive"))
             : g.entitlement === "gamepass" && !g.installed ? qsTr("Included with Game Pass. %1 installs and starts it.").arg(launcher)
             : Format.slowStart(g) || ""
    }
    readonly property string noticeTone: { const g = game || {}; return g.unsupported ? "bad" : rescued || g.warning || g.driveDisconnected ? "warn" : "" }
    readonly property var achievementCards: {
        const a = achievements
        return !a || !a.supported ? [] : a.signIn ? [{ name: qsTr("Sign in to see them"), description: a.signIn }]
             : a.total > 0 ? (a.items || []).slice(0, 12) : []
    }
    function openAchievements() { if (Theme.panes) openScreens("achievements"); else shell.push(Qt.resolvedUrl("AchievementsPage.qml"), { shell: shell, gameId: gameId }) }
    // Pictures, a trailer or a longer text than the page has room for.
    // (The cross has it nowhere else.)
    readonly property bool hasMore: shots.length > 0 || trailer !== "" || fullText.length > (Theme.crossed ? 0 : 320)
    // Drawn by its layout (BlockGame, BladeGame, XmbGame), not here.
    readonly property bool flowing: Theme.crossed
    readonly property bool blocky: Theme.panes || Theme.crossed
    readonly property Item front: blocky ? blocks : body
    Loader {
        id: blocks
        anchors.fill: parent
        active: page.blocky
        visible: active
        focus: active
        sourceComponent: Theme.bladed ? bladePage : Theme.crossed ? crossPage : blockPage
        Component { id: blockPage; BlockGame { owner: page; focus: true } }
        Component { id: crossPage; Xmb.XmbGame { owner: page; focus: true } }
        Component { id: bladePage; BladeGame { owner: page; focus: true } }
    }

    // ---- the page (other themes) ----------------------------------------------
    readonly property real heroHeight: 760      // the art, down to what is under it
    readonly property real barHeight: 92        // the name and the clock, once moved up
    property bool lower: false                  // the player is under the art
    readonly property real wide: page.width - 2 * Theme.margin
    function goLower() {
        lower = true
        ;(trophies.visible ? trophies : allOfIt).forceActiveFocus()
        Sounds.play("move-shelf")
    }
    function goUpper() { lower = false; actions.forceActiveFocus(); Sounds.play("move-shelf") }

    // The art and its shading (PageArt): what the page's glass sits on. Hard-
    // edged, the art ends in a line and moves up with the page; else it stays
    // behind the whole page and darkens towards the foot.
    PageArt {
        visible: !page.blocky
        owner: page
        Rectangle { anchors.fill: parent; color: Theme.background }
        Item {
            y: Theme.panes ? body.y : 0
            width: page.width
            height: Theme.panes ? page.heroHeight : page.height
            clip: true
            GameArt {
                anchors.fill: parent
                kind: "hero"
                art: page.game.art || {}
                title: ""
                provider: page.game.provider || ""
            }
            Rectangle {   // dark behind the words
                anchors.fill: parent
                gradient: Gradient {
                    orientation: Gradient.Horizontal
                    GradientStop { position: 0.0; color: Theme.fade(Theme.background, 0.95) }
                    GradientStop { position: 0.54; color: Theme.fade(Theme.background, 0.78) }
                    GradientStop { position: 0.8; color: Theme.fade(Theme.background, 0.14) }
                    GradientStop { position: 1.0; color: Theme.fade(Theme.background, 0.06) }
                }
            }
        }
        Rectangle {
            visible: !page.blocky
            anchors.fill: parent
            gradient: Gradient {   // the clock's end, then the foot
                GradientStop { position: 0.0; color: Theme.fade(Theme.background, 0.7) }
                GradientStop { position: 0.16; color: Theme.fade(Theme.background, 0) }
                GradientStop { position: 0.45; color: Theme.fade(Theme.background, 0) }
                GradientStop { position: 0.72; color: Theme.fade(Theme.background, 0.86) }
                GradientStop { position: 1.0; color: Theme.fade(Theme.background, 0.95) }
            }
        }
        Rectangle {
            visible: !page.blocky
            anchors.fill: parent
            color: Theme.fade(Theme.background, 0.9)
            opacity: page.lower ? 1 : 0
            Behavior on opacity { NumberAnimation { duration: Motion.moveTime } }
        }
        Rectangle {
            visible: Theme.panes
            y: body.y + page.heroHeight
            width: page.width
            height: Theme.edge
            color: Theme.glassRim
        }
    }

    FocusScope {
        id: body
        visible: !page.blocky
        focus: !page.blocky
        width: page.width
        height: page.height
        y: page.lower ? page.barHeight - page.heroHeight : 0
        Behavior on y { NumberAnimation { duration: Motion.moveTime; easing.type: Motion.curve } }

    Halo { target: info }   // over the art: a soft glow behind the words
    Column {
        id: info
        x: Theme.margin
        y: 100
        width: Math.min(1060, page.wide)
        spacing: 24
        opacity: page.lower ? 0 : 1      // the bar has the name by then
        Behavior on opacity { NumberAnimation { duration: Motion.moveTime } }
        Text {
            width: status.x - Theme.margin - 64
            text: page.game.title || ""
            textFormat: Text.PlainText
            color: Theme.text
            font.family: Theme.displayFont
            font.capitalization: Theme.displayCaps
            font.letterSpacing: Theme.displaySpacing
            // Whole, never cut (F22): a long title is set smaller instead.
            font.pixelSize: Theme.titleSize(page.game.title, width)
            font.weight: Font.Bold
            wrapMode: Text.Wrap       // between letters too, for a name without spaces
            maximumLineCount: 4       // far past any real title
            elide: Text.ElideRight
        }
        Rectangle {   // a Game Pass title under its publisher: how it is played
            visible: !!(page.game.entitlement === "gamepass")
            width: parent.width
            height: gamePassText.implicitHeight + 48
            radius: Theme.radius
            color: Theme.fade("#107c10", 0.22)
            border.color: "#107c10"
            Text {
                id: gamePassText
                anchors { fill: parent; margins: 24 }
                readonly property string launcher: Format.providerName(page.game.partnerLauncher || page.game.provider || "") || ""
                text: {
                    const g = page.game
                    const head = qsTr("Included with Game Pass. %1 installs and starts it.").arg(launcher)
                    if (g.partnerAccountFlow && !g.partnerAccountSignedIn)
                        return head + " " + qsTr("Sign in to %1, then link your Xbox account, to install it.").arg(launcher)
                    if (g.partnerAccountFlow && !g.partnerXboxLinked)
                        return head + " " + qsTr("Link your Xbox account to %1 to install it.").arg(launcher)
                    if (g.partnerNeedsSetup)
                        return head + " " + qsTr("Set up %1 and link your Xbox account to install it.").arg(launcher)
                    return head
                }
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                wrapMode: Text.WordWrap
            }
        }
        Text {   // before installing: this store's games are slow to start
            width: parent.width
            visible: text !== "" && !page.game.unsupported && !page.rescued
            text: Format.slowStart(page.game)
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
            wrapMode: Text.WordWrap
        }
        Rectangle {   // its own client cannot run here; a community client plays it
            visible: page.rescued
            width: parent.width
            height: rescueText.implicitHeight + 48
            radius: Theme.radius
            color: Theme.fade(Theme.good, 0.16)
            border.color: Theme.good
            Text {
                id: rescueText
                anchors { fill: parent; margins: 24 }
                text: {
                    const c = page.clients.find(x => x.replacesVanilla) || {}
                    const lead = page.game.vanillaUnsupported + " "
                    const how = c.installed
                        ? qsTr("%1, a community client, plays it here instead.").arg(c.name)
                        : qsTr("%1, a community client, plays it here: install it from this page.").arg(c.name)
                    return lead + how + (c.notes ? "\n" + c.notes : "")
                }
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                wrapMode: Text.WordWrap
            }
        }
        Rectangle {   // anti-cheat or disconnected drive warning
            visible: !!(page.game.unsupported || page.game.warning || page.game.driveDisconnected)
            width: parent.width
            height: unsupportedText.implicitHeight + 48
            radius: Theme.radius
            color: Theme.fade(page.game.unsupported ? Theme.bad : Theme.warn, 0.2)
            border.color: page.game.unsupported ? Theme.bad : Theme.warn
            Text {
                id: unsupportedText
                anchors { fill: parent; margins: 24 }
                text: (page.game.unsupported
                       ? qsTr("This game cannot run here. %1").arg(page.game.unsupported) : "")
                      || page.game.warning
                      || (page.game.driveDisconnected ? qsTr("Its drive is not connected. Connect %1 to play.").arg(page.game.storageName || qsTr("the drive")) : "")
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                wrapMode: Text.WordWrap
            }
        }
        Column {   // install progress
            visible: !!page.job
            width: parent.width
            spacing: 16
            Text {
                text: page.job ? page.job.stage || "" : ""
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textBody
                font.weight: Font.DemiBold
            }
            ProgressStrip { width: parent.width; height: 10; value: page.job ? page.job.progress : 0 }
            Facts {
                width: parent.width
                items: !page.job ? [] : [
                    { icon: "disk", text: page.job.total > 0 && page.job.downloaded > 0 ? qsTr("%1 of %2").arg(Format.bytes(page.job.downloaded)).arg(Format.bytes(page.job.total)) : "" },
                    { icon: "speed", text: page.job.rate > 0 ? Format.bytes(page.job.rate) + qsTr("/s") : "" }]
            }
        }
        // The facts that matter most, a line each, and beside them what the
        // game is. The rest are under the art.
        Row {
            id: about
            width: parent.width
            spacing: 56
            readonly property real room: Math.max(0, actions.y - 32 - info.y - y)
            Facts {
                id: gameFacts
                width: 380
                room: Math.min(about.room, 5 * (line + spacing))
                items: page.mainFacts
            }
            Text {
                visible: maximumLineCount > 0 && text !== ""
                width: parent.width - (gameFacts.visible ? gameFacts.width + parent.spacing : 0)
                text: page.shortText
                textFormat: Text.PlainText
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                wrapMode: Text.WordWrap
                lineHeight: gameFacts.line + gameFacts.spacing   // level with the facts
                lineHeightMode: Text.FixedHeight
                maximumLineCount: Math.max(0, Math.min(6, Math.floor(about.room / lineHeight)))
                elide: Text.ElideRight
            }
        }
    }
    ActionRow {
        id: actions
        y: page.heroHeight - 164
        width: page.width
        focus: true
        settle: 600   // Install turns into Pause under the finger
        opacity: page.lower ? 0 : 1
        Behavior on opacity { NumberAnimation { duration: Theme.fast } }
        items: page.settled ? page.actionItems : page.actionItems.slice(0, 1)
    }
    Text {   // about the chosen one: which version plays, how the saves stand
        x: Theme.margin
        y: actions.y + actions.height + 18
        width: page.wide
        // Why it cannot run is said above already.
        text: actions.selected && !page.game.unsupported ? actions.selected.subtitle || "" : ""
        opacity: page.lower ? 0 : 1
        Behavior on opacity { NumberAnimation { duration: Theme.fast } }
        textFormat: Text.PlainText
        color: Theme.textDim
        font.family: Theme.font
        font.pixelSize: Theme.textSmall
        elide: Text.ElideRight
    }

    // ---- under the art: achievements, then all there is to know --------------
    component Heading: Text {
        color: Theme.text
        textFormat: Text.PlainText
        font.family: Theme.headingFont
        font.pixelSize: Theme.textBody
        font.weight: Font.Bold
    }
    Column {
        y: page.heroHeight + 28
        width: page.width
        // All of it together, once it is known what there is (no pop-in).
        opacity: page.achievementsIn || patience.done ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: Theme.fast } }
        Timer { id: patience; property bool done: false; interval: 2000; running: true; onTriggered: done = true }
        FocusScope {
            id: trophies
            readonly property var a: page.achievements
            readonly property var cards: page.achievementCards
            visible: cards.length > 0
            width: page.width
            height: 304
            Row {
                x: Theme.margin
                spacing: 24
                Heading { text: qsTr("Achievements") }
                Heading {
                    text: trophies.a && trophies.a.total > 0 ? qsTr("%1 of %2").arg(Format.number(trophies.a.unlocked)).arg(Format.number(trophies.a.total)) : ""
                    color: Theme.textDim
                    font.weight: Font.Normal
                }
            }
            ListView {
                id: trophyRow
                focus: true
                y: 64
                width: page.width
                height: 184
                orientation: ListView.Horizontal
                leftMargin: Theme.margin
                rightMargin: Theme.margin
                spacing: 28
                highlightRangeMode: ListView.ApplyRange
                preferredHighlightBegin: Theme.margin
                preferredHighlightEnd: width - Theme.margin
                highlightMoveDuration: Theme.normal
                model: trophies.cards.length
                delegate: AchievementCard {
                    required property int index
                    entry: trophies.cards[index] || ({})
                    selected: ListView.isCurrentItem && trophyRow.activeFocus
                    z: selected ? 1 : 0
                    onTapped: trophies.open()
                }
                Keys.onPressed: (event) => Sounds.step(trophyRow, event, "across")
            }
            function open() { page.openAchievements() }
            Keys.onPressed: (event) => {
                if (event.key === Qt.Key_Up) { page.goUpper(); event.accepted = true }
                else if (event.key === Qt.Key_Down) {   // all of it shows already: only to what can be chosen
                    if (allOfIt.openable) { allOfIt.forceActiveFocus(); Sounds.play("move-shelf") }
                    event.accepted = true
                }
                else if (Buttons.is(event, Buttons.a)) { open(); event.accepted = true }
            }
        }
        Rectangle { visible: trophies.visible; width: parent.width; height: Theme.edge; color: Theme.panes ? Theme.line : Theme.fade(Theme.text, 0.14) }
        FocusScope {
            id: allOfIt
            width: page.width
            height: 560
            readonly property real lead: trophies.visible ? 36 : 0
            // Pictures and the trailer; without any, a button for a long text.
            readonly property var media: (page.trailer ? [{ trailer: true, picture: page.shots[0] || "" }] : []).concat(page.shots.slice(0, 11).map(s => ({ picture: s })))
            readonly property bool openable: media.length > 0 || words.truncated
            readonly property int lines: media.length ? 5 : 6
            Heading { x: Theme.margin; y: allOfIt.lead; text: qsTr("About") }
            Text {
                id: words
                x: Theme.margin
                y: allOfIt.lead + 60
                width: 760
                text: page.fullText || qsTr("No description or media available for this game.")
                textFormat: Text.PlainText
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                wrapMode: Text.WordWrap
                lineHeight: restOne.line + restOne.spacing
                lineHeightMode: Text.FixedHeight
                maximumLineCount: allOfIt.lines
                elide: Text.ElideRight
            }
            Facts { id: restOne; x: 974; y: words.y; width: 400; items: page.restFacts.slice(0, allOfIt.lines) }
            Facts { x: 1413; y: words.y; width: 411; items: page.restFacts.slice(allOfIt.lines, 2 * allOfIt.lines) }
            ListView {
                id: pictures
                focus: allOfIt.media.length > 0
                visible: allOfIt.media.length > 0
                y: words.y + 5 * words.lineHeight + 24
                width: page.width
                height: 160
                orientation: ListView.Horizontal
                leftMargin: Theme.margin
                rightMargin: Theme.margin
                spacing: 28
                highlightRangeMode: ListView.ApplyRange
                preferredHighlightBegin: Theme.margin
                preferredHighlightEnd: width - Theme.margin
                highlightMoveDuration: Theme.normal
                model: allOfIt.media.length
                delegate: Item {
                    id: shot
                    required property int index
                    readonly property var it: allOfIt.media[index] || ({})
                    readonly property bool chosen: ListView.isCurrentItem && pictures.activeFocus
                    width: 284
                    height: 160
                    z: chosen ? 1 : 0
                    Rounded {
                        anchors.fill: parent
                        Rectangle { anchors.fill: parent; color: Theme.surfaceHigh }
                        Image { anchors.fill: parent; source: shot.it.picture || ""; sourceSize: Qt.size(568, 320); fillMode: Image.PreserveAspectCrop; asynchronous: true }
                        Rectangle { anchors.fill: parent; color: Qt.rgba(0, 0, 0, shot.it.trailer ? 0.5 : 0) }
                    }
                    Row {
                        anchors.centerIn: parent
                        visible: !!shot.it.trailer
                        spacing: 12
                        Icon { name: "play"; size: 32; color: "white"; anchors.verticalCenter: parent.verticalCenter }
                        Heading { text: qsTr("Trailer"); color: "white" }
                    }
                    CardChosen { anchors.fill: parent; selected: shot.chosen }
                    TapHandler { onTapped: { Ui.touchMode = true; page.openAbout() } }
                }
                Keys.onPressed: (event) => Sounds.step(pictures, event, "across")
            }
            ActionButton {
                visible: allOfIt.openable && !allOfIt.media.length
                x: Theme.margin
                y: words.y + 6 * words.lineHeight + 20
                text: qsTr("Read it all")
                selected: allOfIt.activeFocus
                onTapped: page.openAbout()
            }
            Keys.onPressed: (event) => {
                if (event.key === Qt.Key_Up) {
                    if (trophies.visible) { trophies.forceActiveFocus(); Sounds.play("move-shelf") } else page.goUpper()
                    event.accepted = true
                } else if (Buttons.is(event, Buttons.a) && openable) { page.openAbout(); event.accepted = true }
            }
        }
    }
    }

    // The name, once the art has gone, and the clock: over the page.
    Rectangle {
        visible: !page.blocky
        width: page.width
        height: page.barHeight
        color: Theme.panes ? Theme.background : "transparent"
        opacity: page.lower ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: Motion.moveTime } }
        Rectangle { visible: Theme.panes; anchors.bottom: parent.bottom; width: parent.width; height: Theme.edge; color: Theme.glassRim }
        Text {
            anchors { left: parent.left; leftMargin: Theme.margin; verticalCenter: parent.verticalCenter }
            width: status.x - Theme.margin - 64
            text: page.game.title || ""
            textFormat: Text.PlainText
            color: Theme.text
            font.family: Theme.displayFont
            font.capitalization: Theme.displayCaps
            font.letterSpacing: Theme.displaySpacing
            font.pixelSize: 44
            font.weight: Font.Bold
            fontSizeMode: Text.HorizontalFit
            minimumPixelSize: Theme.textSmall
            elide: Text.ElideRight
        }
    }
    StatusRow { id: status; visible: !page.blocky; anchors { right: parent.right; rightMargin: Theme.margin } y: (page.barHeight - height) / 2 }

    // Its facts (Format.facts), with what only this page knows: which drive it
    // is on, which build it is.
    readonly property var gameFactList: {
        const g = game
        if (!g || !g.id) return []
        const drives = ((storageInfo || {}).drives || []).filter(d => d.ready).length
        const list = Format.facts(g, ["developer"])
        const at = list.findIndex(f => f.key === "size")
        const own = [{ icon: "folder", text: g.installed && g.storageName && (drives > 1 || (g.storageId && g.storageId !== "internal")) ? qsTr("On %1").arg(g.storageName) : "" },
                     // Steam has both builds of some games.
                     { icon: "tools", text: g.provider !== "steam" || !g.installed ? "" : g.platform === "windows" ? qsTr("Windows version") : qsTr("Linux version") }]
        list.splice(at < 0 ? list.length : at + 1, 0, ...own)
        return (g.favourite ? [{ key: "favourite", icon: "star", text: qsTr("Favourite") }] : [])
            .concat(list, [{ icon: "user", text: g.developer ? qsTr("By %1").arg(g.developer) : "" }, { icon: "folder", text: g.fileHint || "" }])
    }
    // Beside its name: where it is from, when it was played and how it runs;
    // everything else is under the art.
    readonly property var mainFacts: ["favourite", "source", "played", "time"].concat(game && game.installed ? [] : ["size"], game && game.unsupported ? [] : ["runs"], ["rating"])
        .map(k => gameFactList.find(f => f.key === k)).filter(f => f)
    readonly property var restFacts: gameFactList.filter(f => f.text && !gameFacts.shown.includes(f) && !(game.unsupported && f.key === "runs"))
    // The rest of the actions come together, once it is known which there are
    // (moments; or without the slow ones, after half a second).
    property bool settled: portsIn && savesIn
    Timer { running: true; interval: 500; onTriggered: page.settled = true }

    ConfirmDialog { id: confirm; anchors.fill: parent; returnFocus: page.front }
    OptionsSheet { id: more; plain: true; anchors.fill: parent; title: page.game.title || ""; returnFocus: page.front }
    OptionsSheet { id: savesSheet; anchors.fill: parent; returnFocus: page.front }
    OptionsSheet { id: versionsSheet; anchors.fill: parent; returnFocus: page.front }
    UninstallSheet { id: uninstalls; anchors.fill: parent; returnFocus: page.front; question: confirm; shell: page.shell }

    HintBar {   // the buttons say theirs; under the art there are none
        visible: !page.blocky
        seated: true
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin; bottomMargin: 44 }
        hints: !page.lower ? [] : (allOfIt.activeFocus && !allOfIt.openable ? [] : [{ button: "a", text: qsTr("Open") }])
               .concat([{ button: "y", text: qsTr("More") }, { button: "b", text: qsTr("Back") }])
    }
}
