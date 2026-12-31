import QtQuick
import Mudos

// One game: art, facts, and every action for it.
FocusScope {
    id: page
    property var shell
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
        actions.forceActiveFocus()
        loadDetails()
    }
    function loadDetails() {
        loadFrameGen()
        loadPerfOverlay()
        loadGamepadMode()
        loadPorts()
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
    readonly property string shortText: Format.sentences(fullText, 360)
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
        if (s.state === "conflict") return "Changed here and on " + s.serviceName + ": choose which to keep"
        if (s.state === "error") return s.message || "Could not sync"
        if (s.state === "syncing") return "Syncing with " + s.serviceName + "…"
        if (s.state === "empty") return "Nothing in " + s.serviceName + " yet"
        if (s.syncedAt) return (s.service === "steam" ? "In Steam Cloud, updated " : "Synced with " + s.serviceName + " ")
                               + Format.ago(s.syncedAt)
        return "Synced with " + s.serviceName + " each time you play"
    }
    function openSaves() {
        const s = page.saves, g = page.game
        const sync = () => Busy.run("saves:" + g.id, qsTr("Syncing saves…"), "saves.sync", { gameId: g.id }, r => {
            page.saves = r; shell.toast(page.savesLine(r), r.state === "synced" ? "good" : "info")
        }, { limit: 180000 })
        const resolve = (keep) => Busy.run("saves:" + g.id, qsTr("Syncing saves…"), "saves.resolve", { gameId: g.id, keep: keep }, r => {
            page.saves = r; shell.toast("Saves synced", "good")
        }, { limit: 180000 })
        savesSheet.title = "Cloud saves"
        savesSheet.rows = s.state === "conflict" ? [
            { label: "Keep this console's saves", value: "Replaces " + s.serviceName + "'s",
              action: () => resolve("local") },
            { label: "Use " + s.serviceName + "'s saves", value: "This console's kept aside",
              action: () => resolve("cloud") }]
        : s.service === "steam" ? [{ label: qsTr("Steam syncs these itself"), value: qsTr("As each game starts and ends"), enabled: false }]
        : [{ label: "Sync now", value: "Both ways", action: sync }]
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
        // More… from anywhere on the page: launch options, artwork, moving it.
        else if (Buttons.is(event, Buttons.y) && game && game.id) { page.openMore(); event.accepted = true }
    }

    // The menu: the same rows for every game, in the same places (no rows
    // arriving as replies come in, no menu of a different length from one
    // game to the next). A row that does not apply is greyed out and says
    // why; the variable lists (ports, community clients) are behind Other
    // versions.
    readonly property var actionItems: {
        const g = game
        if (!g || !g.id) return []
        const items = []
        const grey = (text, why) => ({ text: text, subtitle: why, enabled: false })

        // 1. What to do with it now.
        const launcher = g.partnerLauncher ? Format.providerName(g.partnerLauncher) : ""
        const partnerProv = g.partnerLauncher ? Backend.providers.find(p => p.id === g.partnerLauncher) : null
        if (running) {
            items.push({ text: qsTr("Resume"), action: () => shell.resumeGame() })
        } else if (job) {
            const part = job.progress >= 0 ? qsTr("%1%").arg(Format.number(job.progress * 100)) : ""
            items.push(job.kind === "install"
                       ? { text: qsTr("Pause download"), subtitle: Format.timeLeft(job) || job.stage, detail: part,
                           busy: Busy.text("job:" + job.id), action: () => shell.pauseDownload(confirm, job) }
                       : { text: job.stage || qsTr("Working…"), detail: part, enabled: false })
        } else if (page.pausedJob) {
            items.push({ text: qsTr("Resume download"),
                         subtitle: pausedJob.downloaded > 0 && pausedJob.resumable !== false ? qsTr("%1 kept").arg(Format.bytes(pausedJob.downloaded)) : "",
                         busy: Busy.text("job:" + pausedJob.id), action: () => shell.pauseDownload(confirm, pausedJob) })
        } else if (g.unsupported) {
            items.push(grey(qsTr("Play"), qsTr("Cannot run on this console")))
        } else if (g.installed && page.rescued && !page.activeClient) {
            // The original cannot start here: a community client first.
            items.push({ text: qsTr("Play"), subtitle: qsTr("Choose a community client first"),
                         action: () => page.openVersions() })
        } else if (g.installed) {
            items.push({ text: qsTr("Play"), subtitle: page.activeClient ? qsTr("With %1").arg(page.activeClient.name)
                                                 : page.clients.some(c => c.installed) ? qsTr("Original game")
                                                 : page.ports.some(p => p.installed)
                                                 ? (page.playingWith ? qsTr("With %1").arg(page.playingWith) : qsTr("Original game"))
                                                 : "", action: () => shell.launch(g.id) })
        } else if (g.partnerLauncher && (g.partnerAccountFlow || g.partnerNativeInstall || g.partnerGuidedInstall)
                   && g.partnerAccountSignedIn && !g.partnerXboxLinked && partnerProv && partnerProv.xboxLink) {
            // Installing needs the Xbox account linked: that first.
            items.push({ text: qsTr("Link Xbox account"),
                         subtitle: qsTr("Connect Xbox to %1 for Game Pass access").arg(launcher),
                         action: () => shell.openXboxLinkPage(partnerProv, null) })
        } else if (g.partnerLauncher && g.partnerLinkUrl && !(g.partnerAccountFlow || g.partnerNativeInstall || g.partnerGuidedInstall)
                   && !g.partnerReady) {
            items.push({ text: qsTr("Link Xbox account"),
                         subtitle: qsTr("Connect Xbox to %1 for Game Pass access").arg(launcher),
                         action: () => shell.openPartnerLinkPage(g.partnerLauncher, launcher, g.partnerLinkUrl, null) })
        } else if (g.partnerLauncher) {
            const flow = g.partnerAccountFlow || g.partnerNativeInstall || g.partnerGuidedInstall
            items.push({ text: qsTr("Install"),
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
            items.push({ text: qsTr("Install"), detail: Format.bytes(g.downloadSize), busy: shell.installBusy(g.id),
                         action: () => shell.install(g.id) })
        }

        // 2. Other versions: native ports and community clients.
        const versions = page.versionRows()
        items.push(!page.portsIn ? grey(qsTr("Other versions"), qsTr("Checking…"))
                   : versions.length && !running && !job
                   ? { text: qsTr("Other versions"),
                       subtitle: page.versionsLine(), busy: Busy.text("version:" + g.id),
                       action: () => page.openVersions() }
                   : grey(qsTr("Other versions"), running || job ? running ? qsTr("Quit the game first") : qsTr("Once the download has finished")
                                                  : qsTr("There is only one version of this game")))

        // 3. Achievements.
        const a = page.achievements
        items.push(!page.achievementsIn ? grey(qsTr("Achievements"), qsTr("Checking…"))
                   : a && a.supported && (a.total > 0 || a.signIn)
                   ? { text: qsTr("Achievements"),
                       subtitle: a.signIn ? a.signIn
                                 : qsTr("%1 of %2 unlocked").arg(a.unlocked).arg(a.total) + ", " + a.sourceName,
                       detail: a.total ? Math.floor(100 * a.unlocked / a.total) + "%" : "",
                       action: () => shell.push(Qt.resolvedUrl("AchievementsPage.qml"), { shell: shell, gameId: g.id }) }
                   : grey(qsTr("Achievements"), qsTr("This game has none")))

        // 4. Cloud saves.
        const sv = page.saves
        items.push(!page.savesIn ? grey(qsTr("Cloud saves"), qsTr("Checking…"))
                   : sv && sv.supported && (g.installed || sv.syncedAt)
                   ? { text: qsTr("Cloud saves"), subtitle: page.savesLine(sv),
                       detail: sv.state === "conflict" ? qsTr("Choose") : "", busy: Busy.text("saves:" + g.id),
                       action: () => page.openSaves() }
                   : grey(qsTr("Cloud saves"), sv && sv.supported ? qsTr("Once it is installed")
                                               : qsTr("This game does not back up its saves")))

        // 5. Mods.
        items.push(g.supportsMods && !running && !g.unsupported
                   ? { text: qsTr("Mods"), action: () => shell.push(Qt.resolvedUrl("ModsPage.qml"), {
                         shell: shell, gameId: g.id, gameTitle: g.title }) }
                   : grey(qsTr("Mods"), g.supportsMods ? (running ? qsTr("Quit the game first") : qsTr("This game cannot run here")) : qsTr("No mods can be found for this game")))

        // 6. About this game.
        const more = page.shortText.length < page.fullText.length
        items.push(page.trailer || page.shots.length || more
                   ? { text: qsTr("About this game"),
                       subtitle: [more ? qsTr("The full description") : "",
                                  page.trailer ? qsTr("Trailer") : "",
                                  page.shots.length === 1 ? qsTr("1 screenshot") : page.shots.length ? qsTr("%1 screenshots").arg(page.shots.length) : ""].filter(x => x).join(", "),
                       action: () => page.openAbout() }
                   : grey(qsTr("About this game"), qsTr("It is all shown here already")))

        // 7. Uninstall (Quit game while it runs, Cancel while it downloads).
        const hasInstalledPorts = !!(g.ports && g.ports.length > 0)
        if (running)
            items.push({ text: qsTr("Quit game"), danger: true, action: () => shell.quitGame() })
        else if (job || page.pausedJob) {
            const waiting = job || page.pausedJob
            items.push(waiting.kind === "install"
                       ? { text: qsTr("Cancel download"), danger: true, busy: Busy.text("job:" + waiting.id),
                           action: () => shell.cancelDownload(confirm, waiting) }
                       : { text: waiting.kind === "uninstall" ? qsTr("Cancel uninstall")
                                 : waiting.kind === "move" ? qsTr("Cancel move") : qsTr("Cancel"), danger: true, busy: Busy.text("job:" + waiting.id),
                           action: () => shell.cancelDownload(confirm, waiting) })
        }
        else if (g.installed && (page.hasOwnInstall || hasInstalledPorts) && !g.managedInstall && !g.driveDisconnected)
            items.push({ text: qsTr("Uninstall"), detail: g.installSize > 0 ? Format.bytes(g.installSize) : "", danger: true, busy: Busy.text("uninstall:" + g.id),
                         action: () => confirm.ask(qsTr("Uninstall %1?").arg(g.title),
                                                   page.hasOwnInstall ? qsTr("Your saves stay on the console.")
                                                                      : qsTr("Removes the installed native version. Your saves stay on the console."),
                                                   qsTr("Uninstall"),
                                                   () => Busy.run("uninstall:" + g.id, qsTr("Uninstalling…"), "library.uninstall", { gameId: g.id })) })
        else
            items.push(grey(qsTr("Uninstall"), g.installed && g.driveDisconnected ? qsTr("Reconnect %1 first").arg(g.storageName || qsTr("its drive"))
                                              : g.installed && g.managedInstall ? qsTr("From %1").arg(launcher || Format.providerName(g.provider))
                                              : g.installed ? qsTr("See Other versions")
                                              : qsTr("Not installed")))

        // 8. Everything else.
        items.push({ text: qsTr("More…"), busy: Busy.text("more:" + g.id), action: () => page.openMore() })
        return items
    }

    // ---- Other versions: native ports and community clients -------------------
    readonly property var portsOffered: page.ports.filter(p => !p.installed && (page.filesReady || p.how === "pc"))
    function versionsLine() {
        const n = portsOffered.length + page.ports.filter(p => p.installed).length + page.clients.length
        if (page.activeClient) return qsTr("Playing with %1").arg(page.activeClient.name)
        if (page.playingWith) return qsTr("Playing with %1").arg(page.playingWith)
        return n === 1 ? qsTr("1 available") : qsTr("%1 available").arg(n)
    }
    function versionRows() {
        const g = game
        if (!g || !g.id || g.unsupported || g.partnerLauncher) return []
        const rows = []
        // A native version of it (a fan-made port or recompilation): one
        // press, one download. Built on the game's own files: a PC game not
        // installed yet is fetched from its store as part of the same job.
        for (const p of portsOffered)
            rows.push({ label: (page.filesReady ? qsTr("Play with %1") : qsTr("Install with %1")).arg(p.project),
                        subtitle: p.noBuild ? qsTr("Cannot run on this console yet")
                                  : page.filesReady ? qsTr("Native version: uses your copy of the game")
                                  : qsTr("Native version: gets the game too, one download"),
                        enabled: !p.noBuild,
                        action: () => shell.installPort(g.id, p.slug) })
        for (const p of page.ports.filter(p => p.installed))
            rows.push({ label: qsTr("Uninstall %1").arg(p.project), danger: true,
                        subtitle: qsTr("Installed. Which version Play starts is in More…"),
                        action: () => confirm.ask(qsTr("Uninstall %1?").arg(p.project), qsTr("The game itself stays."), qsTr("Uninstall"),
                                                  () => Busy.run("version:" + g.id, qsTr("Removing %1…").arg(p.project), "library.uninstall", { gameId: p.gameId })) })
        // Community clients: install one, choose whether Play uses it, remove it.
        for (const c of page.clients) {
            if (!c.installed) {
                const needsGame = c.layout === "overlay" && !g.installed
                rows.push({ label: qsTr("Install %1").arg(c.name),
                            subtitle: needsGame ? qsTr("Install %1 first: %2 goes into its folder").arg(g.title).arg(c.name)
                                      : c.summary,
                            enabled: !needsGame,
                            action: () => page.clientCall("clients.install", c,
                                                          () => shell.toast(qsTr("Added to downloads"), "info", shell.gameImage(g.id))) })
                continue
            }
            if (!page.rescued || c.enabled === false)
                rows.push({ label: c.enabled ? qsTr("Play the original game") : qsTr("Play with %1").arg(c.name),
                            subtitle: c.enabled ? qsTr("%1 stays installed").arg(c.name)
                                      : qsTr("%1 %2").arg(c.name).arg(c.version),
                            action: () => Busy.run("version:" + g.id, qsTr("Changing…"), "clients.setEnabled",
                                                   { gameId: g.id, client: c.id, enabled: !c.enabled }, null,
                                                   { failed: error => shell.notice(c.name, error) }) })
            rows.push({ label: qsTr("Remove %1").arg(c.name), danger: true,
                        subtitle: c.layout === "overlay" ? qsTr("The game's own files come back")
                                  : qsTr("The game itself stays installed"),
                        action: () => confirm.ask(qsTr("Remove %1?").arg(c.name),
                                                  c.layout === "overlay"
                                                  ? qsTr("Its files leave %1's folder; mods you added stay.").arg(g.title)
                                                  : qsTr("Its folder is deleted. %1 stays installed.").arg(g.title),
                                                  qsTr("Remove"), () => page.clientCall("clients.remove", c)) })
        }
        return rows
    }
    function openVersions() {
        versionsSheet.title = qsTr("Other versions")
        versionsSheet.rows = versionRows()
        versionsSheet.show()
    }

    function openMore() {
        const g = game
        // One of its choices, sent: the "More…" row it came from says so.
        const change = (text, method, params, done) => Busy.run("more:" + g.id, text, method, Object.assign({ gameId: g.id }, params), done)
        const installedPorts = page.ports.filter(p => p.installed)
        // Always the same rows; one that does not apply is greyed out.
        const portRows = [installedPorts.length ? {
              label: qsTr("Game version"), value: page.playingWith || qsTr("Original game"),
              current: g.playVia || "game",
              choices: [{ value: "game", text: qsTr("Original game"),
                          detail: page.hasOwnInstall ? "" : qsTr("Installs it") }]
                       .concat(installedPorts.map(p => ({ value: p.gameId, text: p.project }))),
              pick: (v) => {
                  if (v === "game" && !page.hasOwnInstall)
                      change(qsTr("Changing the version…"), "library.setPlayWith", { via: "game" }, () => shell.installGame(g.id))
                  else change(qsTr("Changing the version…"), "library.setPlayWith", { via: v })
              } }
            : { label: qsTr("Game version"), value: qsTr("Original game"), enabled: false,
                subtitle: qsTr("There is only one version of this game") }]
            const readyDrives = ((page.storageInfo || {}).drives || []).filter(d => d.ready)
            const needBytes = (g.installSize || 0) + 128 * 1024 * 1024
            const movable = g.installed && page.hasOwnInstall && g.canMove !== false && !g.driveDisconnected && !g.managedInstall
            const otherDrives = movable ? readyDrives.filter(d => d.id !== (g.storageId || "internal")) : []
            const moveRows = [otherDrives.length ? {
                label: qsTr("Move to another drive"),
                value: g.storageName || qsTr("Internal Storage"),
                current: "",
                choices: otherDrives.map(d => {
                    const fits = !d.free || d.free >= needBytes
                    return {
                        value: d.id,
                        text: d.name,
                        enabled: fits,
                        subtitle: fits ? "" : qsTr("Not enough space (%1 free)").arg(Format.bytes(d.free || 0)),
                        detail: fits ? qsTr("%1 free").arg(Format.bytes(d.free || 0)) : ""
                    }
                }),
                pick: (sid) => {
                    const dest = otherDrives.find(d => d.id === sid)
                    if (!dest) return
                    const size = g.installSize || 0
                    const srcName = g.storageName || qsTr("Internal Storage")
                    const afterFree = dest.free ? Math.max(0, dest.free - size) : 0
                    const body = (size > 0
                        ? qsTr("Moves %1 from %2 to %3.").arg(Format.bytes(size)).arg(srcName).arg(dest.name)
                        : qsTr("Moves this game from %1 to %2.").arg(srcName).arg(dest.name))
                        + (size > 0 && dest.free ? " " + qsTr("About %1 will remain free on %2.").arg(Format.bytes(afterFree)).arg(dest.name) : "")
                        + " " + qsTr("The original copy is only removed after the copy finishes safely.")
                    confirm.ask(qsTr("Move %1 to %2?").arg(g.title).arg(dest.name), body, qsTr("Move"),
                                () => Busy.run("move:" + g.id, qsTr("Starting the move…"), "storage.moveGame",
                                               { gameId: g.id, targetStorageId: sid },
                                               () => shell.toast(qsTr("Moving %1 to %2…").arg(g.title).arg(dest.name), "info")))
                }
            } : { label: qsTr("Move to another drive"), enabled: false,
                  subtitle: !g.installed ? qsTr("Not installed")
                            : g.moveReason ? g.moveReason
                            : !movable ? qsTr("Its store decides where it is kept")
                            : qsTr("No other drive connected") }]
            more.rows = [
            { label: g.favourite ? qsTr("Remove from favourites") : qsTr("Add to favourites"),
              action: () => change(g.favourite ? qsTr("Removing from favourites…") : qsTr("Adding to favourites…"),
                                   "library.setFavourite", { favourite: !g.favourite }, () => {
                  shell.toast(g.favourite ? "Removed from favourites" : "Added to favourites", "good", "", g.favourite ? "" : "favourite")
              }) }].concat(moveRows, [
            { label: qsTr("Launch options"),
              subtitle: qsTr("If it won't start, or for extra settings"),
              action: () => shell.push(Qt.resolvedUrl("GameLaunchOptionsPage.qml"), {
                  shell: shell, gameId: g.id, gameTitle: g.title || "",
                  provider: g.provider || "", platform: g.platform || ""
              }) },
            { label: qsTr("Change artwork"),
              action: () => shell.push(Qt.resolvedUrl("ArtworkPage.qml"), { shell: shell, gameId: g.id }) },
            { label: qsTr("Refresh pictures and description"),
              action: () => change(qsTr("Asking for its info…"), "metadata.refresh", {}, () => shell.toast("Looking up " + g.title + "…", "info")) },
            page.frameGen && page.frameGen.reason
            ? { label: "Frame generation", value: "Not set up",   // the Tools page says what is missing
                action: () => shell.push(Qt.resolvedUrl("FrameGenPage.qml"), { shell: shell }) }
            : { label: "Frame generation",
              value: !page.frameGen ? "" : page.frameGen.enabled ? "On" : "Off",
              current: page.frameGen && page.frameGen.enabled ? "on" : "off",
              // Per game only (B34). An emulator runs one frame per frame
              // shown: generated frames slow it down, so it says so.
              choices: [{ value: "off", text: "Off" },
                        { value: "on", text: "On",
                          detail: page.frameGen && page.frameGen.emulated
                                  ? qsTr("Emulated games run slower with it") : qsTr("For games below the screen's refresh rate") }],
              pick: (v) => change(qsTr("Changing…"), "framegen.setGame", { mode: v }, r => {
                  page.frameGen = r; shell.toast("Frame generation " + (r.enabled ? "on" : "off") + " for " + g.title, "good")
              }) },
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
            { label: g.hidden ? qsTr("Show in the library again") : qsTr("Hide from the library"),
              action: () => change(g.hidden ? qsTr("Showing it again…") : qsTr("Hiding it…"), "library.setHidden", { hidden: !g.hidden }, () => {
                  shell.toast(g.hidden ? g.title + " is back in the library"
                                            : g.title + " is hidden. Options › Show › Hidden games lists it.", "good")
              }) }]).concat(portRows)
        more.show()
    }

    // The art, its shading and the actions' panel: what the actions' glass
    // sits on (PageArt), so under Liquid the selection refracts the art.
    PageArt {
        owner: page
        GameArt {
            anchors.fill: parent
            kind: "hero"
            art: page.game.art || {}
            title: ""
            provider: page.game.provider || ""
        }
        Rectangle {
            anchors.fill: parent
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0.0; color: Theme.fade(Theme.background, 0.96) }
                GradientStop { position: 0.5; color: Theme.fade(Theme.background, 0.78) }
                GradientStop { position: 0.62; color: Theme.fade(Theme.background, 0.4) }
                GradientStop { position: 1.0; color: Theme.fade(Theme.background, 0.55) }
            }
        }
        Rectangle {
            id: actionsPanel
            x: page.width - Theme.margin - page.actionsWidth
            y: page.contentTop - 16
            width: page.actionsWidth
            height: Math.min(page.height - y - page.bottomRoom + 16, actions.height + 32)
            radius: Theme.radius
            // A theme of hard-edged blocks has no see-through panels.
            readonly property bool hard: Theme.surfaceStyle.material === "brutal"
            color: hard ? Theme.glass : Theme.fade(Theme.background, 0.78)
            border.width: hard ? Theme.surfaceStyle.rimWidth : 1
            border.color: hard ? Theme.surfaceStyle.rim : Theme.fade(Theme.text, 0.08)
        }
    }

    // OBS-02: two columns that use the whole screen. The facts on the left,
    // every action in a column of its own on the right, as tall as the
    // screen allows, its rows sized so the whole list fits: never scrolled.
    readonly property real contentTop: 140
    readonly property real bottomRoom: 150      // the hints
    readonly property real actionsWidth: Math.min(700, Math.round(page.width * 0.36))

    Halo { target: info }   // over the art: a soft glow behind the words
    Column {
        id: info
        anchors { left: parent.left; top: parent.top; leftMargin: Theme.margin; topMargin: page.contentTop }
        width: Math.min(960, actionsPanel.x - Theme.margin - 64)
        spacing: 24
        Row {
            spacing: 24
            Text {
                text: Format.sourceName(page.game)
                color: Theme.accentText
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                font.weight: Font.DemiBold
                font.capitalization: Font.AllUppercase
                font.letterSpacing: 2
            }
            Text {
                visible: !!page.game.favourite
                text: "★ " + qsTr("Favourite")
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
            }
        }
        Text {
            width: parent.width
            text: page.game.title || ""
            textFormat: Text.PlainText
            color: Theme.text
            font.family: Theme.displayFont
            font.capitalization: Theme.displayCaps
            font.letterSpacing: Theme.displaySpacing
            // Whole, never cut (F22): a long title is set smaller instead.
            font.pixelSize: (page.game.title || "").length > 34 ? Theme.textTitle : Theme.textHero
            font.weight: Font.Bold
            wrapMode: Text.Wrap       // between letters too, for a name without spaces
            maximumLineCount: 4       // far past any real title
            elide: Text.ElideRight
        }
        Text {
            visible: !!(page.game && page.game.fileHint)
            width: parent.width
            text: qsTr("ROM file: %1").arg((page.game && page.game.fileHint) || "")
            textFormat: Text.PlainText
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
            wrapMode: Text.Wrap
            maximumLineCount: 2
            elide: Text.ElideRight
        }
        Column {
            width: parent.width
            spacing: 8
            Facts {   // what the game is
                width: parent.width
                items: [page.game.year ? String(page.game.year) : "", (page.game.genres || []).slice(0, 3).join(", "), page.game.developer || ""]
            }
            Facts {   // how good it is, and how it runs here
                width: parent.width
                ink: Theme.textDim
                items: {
                    const g = page.game, c = g.compat && g.compat.label ? g.compat : null
                    // The plain answer; the rating it comes from is in Launch options.
                    return [g.rating ? qsTr("Rated %1").arg(Format.number(g.rating)) : "",
                            // Which build is on the console (Steam has both for some games).
                            g.provider !== "steam" || !g.installed ? "" : g.platform === "windows" ? qsTr("Windows version") : qsTr("Linux version"),
                            c ? c.plain || c.label : ""]
                }
            }
        }
        Facts {   // on this console: its size (or the download's), and the time spent in it
            width: parent.width
            ink: Theme.textDim
            items: {
                const g = page.game
                const size = Format.bytes(g.installed ? g.installSize : g.downloadSize || g.installSize)
                const readyCount = ((page.storageInfo || {}).drives || []).filter(d => d.ready).length
                const showDrive = g.installed && g.storageName && (readyCount > 1 || (g.storageId && g.storageId !== "internal"))
                const known = g.installed ? g.installSize : g.downloadSize || g.installSize
                return [!known ? (showDrive ? (g.driveDisconnected ? qsTr("On %1, disconnected") : qsTr("On %1")).arg(g.storageName) : "")
                        : !g.installed ? qsTr("%1 download").arg(size)
                        : !showDrive ? qsTr("%1 installed").arg(size)
                        : (g.driveDisconnected ? qsTr("%1 on %2, disconnected") : qsTr("%1 on %2")).arg(size).arg(g.storageName),
                        g.playtime >= 60 ? qsTr("%1 played").arg(Format.duration(g.playtime)) : "",
                        g.lastPlayed ? qsTr("Last played %1").arg(Format.ago(g.lastPlayed)) : ""]
            }
        }
        Text {
            width: parent.width
            visible: !!page.shortText
            text: page.shortText
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textBody
            wrapMode: Text.WordWrap
            lineHeight: 1.15
            // The rest is in About this game: the facts never run under the hints.
            maximumLineCount: 7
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
                readonly property string launcher: Format.providerName(page.game.partnerLauncher || page.game.provider)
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
            spacing: 8
            Text {
                text: page.job ? page.job.stage + (page.job.progress >= 0 ? "\u00a0\u00a0\u00a0 " + qsTr("%1%").arg(Format.number(page.job.progress * 100)) : "")
                                 + (page.job.rate > 0 ? "\u00a0\u00a0\u00a0 " + Format.bytes(page.job.rate) + "/s" : "") : ""
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textBody
            }
            ProgressStrip { width: parent.width; height: 10; value: page.job ? page.job.progress : 0 }
        }
    }
    MenuList {
        id: actions
        settle: 600   // Install turns into Pause under the finger
        // As many rows as there are actions, shrunk (to a floor that still
        // holds a subtitle) when there are more than the full size fits.
        readonly property real room: page.height - page.contentTop - page.bottomRoom
        readonly property int rows: Math.max(1, page.actionItems.length)
        // On the panel (in PageArt, so placed by its coordinates: the art fills the page).
        x: actionsPanel.x + 16
        y: actionsPanel.y + 16
        width: actionsPanel.width - 32
        backed: false   // actionsPanel is its panel
        rowHeight: Math.max(64, Math.min(84, Math.floor((room - spacing * (rows - 1)) / rows)))
        height: Math.min(implicitHeight, room)
        interactive: contentHeight > height
        focus: true
        items: page.actionItems
    }

    ConfirmDialog { id: confirm; anchors.fill: parent; returnFocus: actions }
    OptionsSheet { id: more; anchors.fill: parent; title: page.game.title || ""; returnFocus: actions }
    OptionsSheet { id: savesSheet; anchors.fill: parent; returnFocus: actions }
    OptionsSheet { id: versionsSheet; anchors.fill: parent; returnFocus: actions }

    HintBar {
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin; bottomMargin: 56 }
        hints: [{ button: "a", text: "Select" }, { button: "y", text: "More" }, { button: "b", text: "Back" }]
    }
}
