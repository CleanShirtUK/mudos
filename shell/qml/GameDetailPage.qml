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
                               || ports.map(p => shell.jobFor(p.gameId)).find(j => !!j)
                               || clients.map(c => shell.jobFor("client:" + c.id + ":" + gameId)).find(j => !!j) || null
    // Community clients for it (ReSkate, Northstar): [{id, name, summary,
    // installed, enabled, replacesVanilla, layout, notes, version}].
    readonly property var clients: (game && game.communityClients) || []
    readonly property var activeClient: clients.find(c => c.enabled) || null
    // Its own client cannot run here (EA Javelin) but a community client plays it.
    readonly property bool rescued: !!(game && game.vanillaUnsupported)
    function clientCall(method, c, done) {
        Backend.call(method, { gameId: gameId, client: c.id }, function (result, error) {
            if (error) shell.notice(qsTr("%1 for %2").arg(c.name).arg(game.title), error)
            else if (done) done(result)
        })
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
    function loadSaves() {
        Backend.call("saves.status", { gameId: gameId }, (r, err) => { if (!err) page.saves = r })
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
        const sync = () => Backend.call("saves.sync", { gameId: g.id }, (r, err) => {
            if (err) shell.toast(err, "bad"); else { page.saves = r; shell.toast(page.savesLine(r), r.state === "synced" ? "good" : "info") }
        })
        const resolve = (keep) => Backend.call("saves.resolve", { gameId: g.id, keep: keep }, (r, err) => {
            if (err) shell.toast(err, "bad"); else { page.saves = r; shell.toast("Saves synced", "good") }
        })
        savesSheet.title = "Cloud saves"
        savesSheet.rows = s.state === "conflict" ? [
            { label: "Keep this console's saves", value: "Replaces " + s.serviceName + "'s",
              action: () => resolve("local") },
            { label: "Use " + s.serviceName + "'s saves", value: "This console's kept aside",
              action: () => resolve("cloud") }]
        : s.service === "steam" ? [{ label: "Steam syncs these itself", value: "As each game starts and ends" }]
        : [{ label: "Sync now", value: "Both ways", action: sync }]
        savesSheet.show()
    }
    // Its achievements, where it has them (achievements.forGame): progress
    // here, every one on AchievementsPage.
    property var achievements: null
    function loadAchievements() {
        Backend.call("achievements.forGame", { gameId: gameId }, (r, err) => { if (!err) page.achievements = r })
    }
    // PC ports and recompilations that play this game: [{slug, project, how,
    // gameId (the port's), installed}]. They are only ever shown here.
    property var ports: []
    function loadPorts() {
        Backend.call("ports.forGame", { gameId: gameId }, (r, err) => { if (!err) page.ports = r || [] })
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

    readonly property var actionItems: {
        const g = game
        if (!g || !g.id) return []
        const items = []
        if (running) {
            items.push({ text: "Resume", action: () => shell.resumeGame() })
            items.push({ text: "Quit game", danger: true, action: () => shell.quitGame() })
        } else if (job) {
            items.push({ text: "Cancel " + (job.kind === "uninstall" ? "uninstall" : "download"),
                         subtitle: job.stage, detail: job.progress >= 0 ? Math.round(job.progress * 100) + "%" : "", action: () => Backend.call("jobs.cancel", { jobId: job.id }) })
        } else if (g.unsupported) {
            // Nothing to install or play: the reason is shown above.
        } else if (g.installed && page.rescued && !page.activeClient) {
            // The original cannot start here: its community client first (below).
        } else if (g.installed) {
            items.push({ text: "Play", subtitle: page.activeClient ? qsTr("With %1").arg(page.activeClient.name)
                                                 : page.clients.some(c => c.installed) ? qsTr("Original game")
                                                 : page.ports.some(p => p.installed)
                                                 ? (page.playingWith ? "With " + page.playingWith : "Original game")
                                                 : "", action: () => shell.launch(g.id) })
        } else if (g.partnerLauncher) {
            const launcher = Format.providerName(g.partnerLauncher)
            if (g.partnerAccountFlow || g.partnerNativeInstall || g.partnerGuidedInstall) {
                items.push({ text: qsTr("Install"),
                             subtitle: !g.partnerAccountSignedIn ? qsTr("Sign in to %1 to install").arg(launcher)
                                       : !g.partnerXboxLinked ? qsTr("Link Xbox account to %1").arg(launcher)
                                       : !g.partnerClientReady ? qsTr("Finish %1 runtime sign-in").arg(launcher)
                                       : g.partnerNativeInstall ? qsTr("Downloads in Mudos · %1").arg(launcher)
                                       : qsTr("Installs with %1").arg(launcher),
                             detail: Format.bytes(g.downloadSize),
                             action: () => shell.installPartner(g.id) })
            } else {
                items.push({ text: qsTr("Install"),
                             subtitle: !g.partnerReady ? qsTr("Sets up %1 & installs via Game Pass").arg(launcher)
                                       : g.partnerNeedsSetup ? qsTr("Opens %1 · Link Xbox account").arg(launcher)
                                       : qsTr("Opens %1 to install").arg(launcher),
                             action: () => shell.installPartner(g.id) })
            }
        } else {
            items.push({ text: "Install", detail: Format.bytes(g.downloadSize), action: () => shell.install(g.id) })
        }
        if (!running && !job && !g.unsupported && !g.installed && g.partnerLauncher) {
            const launcher = Format.providerName(g.partnerLauncher)
            if (g.partnerAccountFlow || g.partnerNativeInstall || g.partnerGuidedInstall) {
                const partnerProv = Backend.providers.find(p => p.id === g.partnerLauncher)
                if (g.partnerAccountSignedIn && !g.partnerXboxLinked && partnerProv && partnerProv.xboxLink) {
                    items.push({ text: qsTr("Link Xbox account"),
                                 subtitle: qsTr("Connect Xbox to %1 for Game Pass access").arg(launcher),
                                 action: () => shell.openXboxLinkPage(partnerProv, null) })
                }
            } else if (g.partnerLinkUrl) {
                items.push({ text: qsTr("Link Xbox account"),
                             subtitle: qsTr("Connect Xbox to %1 for Game Pass access").arg(launcher),
                             action: () => shell.openPartnerLinkPage(g.partnerLauncher, launcher, g.partnerLinkUrl, null) })
            }
        }
        // A native version of it (a fan-made port or recompilation): one
        // press, one download. Built on the game's own files: a PC game not
        // installed yet is fetched from its store as part of the same job.
        if (!running && !job && !g.unsupported && !g.partnerLauncher)
            for (const p of page.ports.filter(p => !p.installed)) {
                if (!page.filesReady && p.how !== "pc") continue
                items.push({ text: (page.filesReady ? "Play with " : "Install with ") + p.project,
                             subtitle: p.noBuild ? "Cannot run on this console yet"
                                       : page.filesReady ? "Native version: uses your copy of the game"
                                       : "Native version: gets the game too, one download",
                             enabled: !p.noBuild,
                             action: () => shell.installPort(g.id, p.slug) })
            }
        // Community clients: install one, choose whether Play uses it, remove it.
        if (!running && !job)
            for (const c of page.clients) {
                if (!c.installed) {
                    const needsGame = c.layout === "overlay" && !g.installed
                    items.push({ text: qsTr("Install %1").arg(c.name),
                                 subtitle: needsGame ? qsTr("Install %1 first: %2 goes into its folder").arg(g.title).arg(c.name)
                                           : c.summary,
                                 enabled: !needsGame,
                                 action: () => page.clientCall("clients.install", c,
                                                               () => shell.toast(qsTr("Added to downloads"), "info", shell.gameImage(g.id))) })
                    continue
                }
                if (!page.rescued || c.enabled === false)
                    items.push({ text: c.enabled ? qsTr("Play the original game") : qsTr("Play with %1").arg(c.name),
                                 subtitle: c.enabled ? qsTr("%1 stays installed").arg(c.name)
                                           : qsTr("%1 %2").arg(c.name).arg(c.version),
                                 action: () => Backend.call("clients.setEnabled",
                                                            { gameId: g.id, client: c.id, enabled: !c.enabled },
                                                            function (r, error) { if (error) shell.notice(c.name, error) }) })
                items.push({ text: qsTr("Remove %1").arg(c.name), danger: true,
                             subtitle: c.layout === "overlay" ? qsTr("The game's own files come back")
                                       : qsTr("The game itself stays installed"),
                             action: () => confirm.ask(qsTr("Remove %1?").arg(c.name),
                                                       c.layout === "overlay"
                                                       ? qsTr("Its files leave %1's folder; mods you added stay.").arg(g.title)
                                                       : qsTr("Its folder is deleted. %1 stays installed.").arg(g.title),
                                                       qsTr("Remove"), () => page.clientCall("clients.remove", c)) })
            }
        const a = page.achievements
        if (a && a.supported && (a.total > 0 || a.signIn))
            items.push({ text: "Achievements",
                         subtitle: a.signIn ? a.signIn
                                   : a.unlocked + " of " + a.total + " unlocked  ·\u00a0" + a.sourceName,
                         detail: a.total ? Math.floor(100 * a.unlocked / a.total) + "%" : "",
                         action: () => shell.push(Qt.resolvedUrl("AchievementsPage.qml"), { shell: shell, gameId: g.id }) })
        const sv = page.saves
        if (sv && sv.supported && (g.installed || sv.syncedAt))
            items.push({ text: "Cloud saves", subtitle: page.savesLine(sv),
                         detail: sv.state === "conflict" ? "Choose" : "",
                         action: () => page.openSaves() })
        if (g.installed && !running && !job && page.hasOwnInstall && !g.managedInstall)
            items.push({ text: "Uninstall", detail: Format.bytes(g.installSize), danger: true,
                         action: () => confirm.ask("Uninstall " + g.title + "?",
                                                   "Your saves stay on the console.", "Uninstall",
                                                   () => Backend.call("library.uninstall", { gameId: g.id })) })
        if (g.supportsMods && !running && !g.unsupported)
            items.push({ text: qsTr("Mods"), action: () => shell.push(Qt.resolvedUrl("ModsPage.qml"), {
                shell: shell, gameId: g.id, gameTitle: g.title
            }) })
        if (page.trailer || page.shots.length || page.shortText.length < page.fullText.length)
            items.push({ text: "About this game",
                         subtitle: [page.shortText.length < page.fullText.length ? "The full description" : "",
                                    page.trailer ? "Trailer" : "", page.shots.length ? page.shots.length + " screenshots" : ""].filter(x => x).join("  ·\u00a0"),
                         action: () => page.openAbout() })
        items.push({ text: "More…", action: () => page.openMore() })
        return items
    }

    function openMore() {
        const g = game
        const installedPorts = page.ports.filter(p => p.installed)
        const portRows = installedPorts.length ? [
            { label: "Game version", value: page.playingWith || "Original game",
              current: g.playVia || "game",
              choices: [{ value: "game", text: "Original game",
                          detail: page.hasOwnInstall ? "" : "Installs it" }]
                       .concat(installedPorts.map(p => ({ value: p.gameId, text: p.project }))),
              pick: (v) => {
                  if (v === "game" && !page.hasOwnInstall)
                      Backend.call("library.setPlayWith", { gameId: g.id, via: "game" }, () => shell.installGame(g.id))
                  else Backend.call("library.setPlayWith", { gameId: g.id, via: v }, (r, err) => { if (err) shell.toast(err, "bad") })
              } }]
            .concat(installedPorts.map(p => ({
                label: "Uninstall " + p.project,
                action: () => confirm.ask("Uninstall " + p.project + "?", "The game itself stays.", "Uninstall",
                                          () => Backend.call("library.uninstall", { gameId: p.gameId }))
            }))) : []
            const readyDrives = ((page.storageInfo || {}).drives || []).filter(d => d.ready)
            const otherDrives = (g.installed && page.hasOwnInstall && !!g.installPath && !g.driveDisconnected && !g.managedInstall)
                ? readyDrives.filter(d => d.id !== (g.storageId || "internal")) : []
            const moveRows = otherDrives.length ? [{
                label: "Move to another drive",
                value: g.storageName || "Internal Storage",
                current: "",
                choices: otherDrives.map(d => ({
                    value: d.id, text: d.name, detail: Format.bytes(d.free || 0) + " free"
                })),
                pick: (sid) => Backend.call("storage.moveGame", { gameId: g.id, targetStorageId: sid }, (r, err) => {
                    shell.toast(err ? err : "Moving " + g.title + "…", err ? "bad" : "info")
                })
            }] : []
            more.rows = portRows.concat(moveRows).concat([
            { label: g.favourite ? "Remove from favourites" : "Add to favourites",
              action: () => Backend.call("library.setFavourite", { gameId: g.id, favourite: !g.favourite }, (r, err) => {
                  if (err) shell.toast(err, "bad")
                  else shell.toast(g.favourite ? "Removed from favourites" : "Added to favourites", "good")
              }) },
            { label: "Launch options",
              value: "How it starts",
              action: () => shell.push(Qt.resolvedUrl("GameLaunchOptionsPage.qml"), {
                  shell: shell, gameId: g.id, gameTitle: g.title || "",
                  provider: g.provider || "", platform: g.platform || ""
              }) },
            { label: "Change artwork",
              action: () => shell.push(Qt.resolvedUrl("ArtworkPage.qml"), { shell: shell, gameId: g.id }) },
            { label: "Look up game info again",
              action: () => Backend.call("metadata.refresh", { gameId: g.id }, (r, err) => {
                  shell.toast(err ? err : "Looking up " + g.title + "…", err ? "bad" : "info")
              }) },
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
              pick: (v) => Backend.call("framegen.setGame", { gameId: g.id, mode: v }, (r, err) => {
                  if (err) shell.toast(err, "bad")
                  else { page.frameGen = r; shell.toast("Frame generation " + (r.enabled ? "on" : "off") + " for " + g.title, "good") }
              }) },
            { label: "Performance overlay",
              value: !page.perfGame ? ""
                     : page.perfGame.level === "default"
                       ? "Console default (" + shell.perfLevelName(page.perfGame.effective) + ")"
                       : shell.perfLevelName(page.perfGame.level),
              current: page.perfGame ? String(page.perfGame.level) : "default",
              choices: [
                  { value: "default", text: "Use console default", detail: "System › Performance overlay" },
                  { value: "0", text: "Off" },
                  { value: "1", text: "FPS" },
                  { value: "2", text: "Compact" },
                  { value: "3", text: "Detailed" },
                  { value: "4", text: "Full" },
              ],
              pick: (v) => Backend.call("perfoverlay.setGame", { gameId: g.id, level: v === "default" ? "default" : parseInt(v) }, (r, err) => {
                  if (err) shell.toast(err, "bad")
                  else { page.perfGame = r; shell.toast("Overlay for " + g.title + ": " + shell.perfLevelName(r.effective), "good") }
              }) },
            { label: "Gamepad mode",
              value: !page.gamepadGame ? "Gamepad (default)"
                     : page.gamepadGame.mode === "default" ? "Recommended (" + page.gamepadGame.profile.name + ")"
                     : page.gamepadGame.mode === "custom" ? "Custom (remapped)"
                     : (page.gamepadGame.profile ? page.gamepadGame.profile.name : page.gamepadGame.mode),
              current: page.gamepadGame ? page.gamepadGame.mode : "default",
              choices: (() => {
                  const list = [{ value: "default", text: "Recommended for this game" }]
                  const profs = (page.gamepadGame && page.gamepadGame.profiles) || (shell && shell.gamepadProfiles) || []
                  for (const p of profs)
                      list.push({ value: p.id, text: p.name, detail: p.builtin ? "Built-in" : "Custom profile" })
                  list.push({ value: "custom", text: "Custom (remap for this game)…",
                              detail: page.gamepadGame && page.gamepadGame.customProfile ? "Edit remap" : "Configure" })
                  return list
              })(),
              pick: (v) => {
                  if (v === "custom") {
                      const base = (page.gamepadGame && page.gamepadGame.customProfile) || null
                      shell.push(Qt.resolvedUrl("GamepadProfileEditor.qml"), {
                          shell: shell,
                          gameId: g.id,
                          gameTitle: g.title || "",
                          initialProfile: base,
                          onSaved: (r) => { page.gamepadGame = r },
                      })
                      return
                  }
                  Backend.call("gamepad.setGame", { gameId: g.id, mode: v }, (r, err) => {
                      if (err) shell.toast(err, "bad")
                      else {
                          page.gamepadGame = r
                          shell.toast("Gamepad mode for " + g.title + ": " + (r.profile ? r.profile.name : v), "good")
                      }
                  })
              } },
            { label: g.hidden ? "Show in the library again" : "Hide from the library",
              action: () => Backend.call("library.setHidden", { gameId: g.id, hidden: !g.hidden }, (r, err) => {
                  if (err) shell.toast(err, "bad")
                  else shell.toast(g.hidden ? g.title + " is back in the library"
                                            : g.title + " is hidden. Options › Show › Hidden games lists it.", "good")
              }) }])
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
            y: page.contentTop - 24
            width: page.actionsWidth
            height: Math.min(page.height - y - page.bottomRoom + 24, actions.height + 48)
            radius: Theme.radius
            color: Theme.fade(Theme.background, 0.62)
            border.width: 1
            border.color: Theme.fade(Theme.text, 0.08)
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
        spacing: 22
        Text {
            text: Format.sourceName(page.game)
            color: Theme.accent
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
            font.weight: Font.DemiBold
            font.capitalization: Font.AllUppercase
            font.letterSpacing: 2
        }
        Text {
            width: parent.width
            text: page.game.title || ""
            color: Theme.text
            font.family: Theme.displayFont
            font.capitalization: Theme.displayCaps
            font.letterSpacing: Theme.displaySpacing
            // Whole, never cut (F22): a long title is set smaller instead.
            font.pixelSize: (page.game.title || "").length > 34 ? Theme.textTitle : Theme.textHero
            font.weight: Font.Bold
            wrapMode: Text.WordWrap
        }
        Text {   // what the game is: year, genres, maker, rating
            visible: text !== ""
            width: parent.width
            text: {
                const g = page.game
                const parts = []
                if (g.favourite) parts.push("★ Favourite")
                if (g.year) parts.push(g.year)
                if ((g.genres || []).length) parts.push(g.genres.slice(0, 3).join(", "))
                if (g.developer) parts.push(g.developer)
                if (g.rating) parts.push("Rated " + g.rating)
                // Which build is on the console (Steam has both for some games).
                if (g.provider === "steam" && g.installed)
                    parts.push(g.platform === "windows" ? "Windows version, through Proton" : "Linux version")
                if (g.compat && g.compat.label) {
                    // The plain answer, then the exact ratings it comes from.
                    let c = g.compat.plain || g.compat.label
                    if (g.compat.upstream && !["emulator", "rpcs3", "kyty"].includes(g.compat.source))
                        c += " (" + g.compat.upstream + ")"
                    else if (g.compat.deckLabel) c += " ·\u00a0" + g.compat.deckLabel
                    parts.push(c)
                }
                return parts.join("  ·\u00a0")
            }
            color: Theme.text
            font.family: Theme.font
            font.pixelSize: Theme.textBody
            wrapMode: Text.WordWrap
        }
        Text {
            width: parent.width
            wrapMode: Text.WordWrap
            text: {
                const g = page.game
                const parts = []
                // Its size: on the console, or to download (when the store says).
                if (g.installed && g.installSize) parts.push(Format.bytes(g.installSize) + " installed")
                else if (!g.installed && (g.downloadSize || g.installSize))
                    parts.push(Format.bytes(g.downloadSize || g.installSize) + " download")
                if (g.installed && g.storageName && g.storageId && g.storageId !== "internal")
                    parts.push(g.driveDisconnected ? g.storageName + " (Disconnected)" : "On " + g.storageName)
                if (g.playtime >= 60) parts.push(Format.duration(g.playtime) + " played")
                if (g.lastPlayed) parts.push("Last played " + Format.ago(g.lastPlayed))
                return parts.join("  ·\u00a0")
            }
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textBody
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
            height: gamePassText.implicitHeight + 40
            radius: Theme.radius
            color: Theme.fade("#107c10", 0.22)
            border.color: "#107c10"
            Text {
                id: gamePassText
                anchors { fill: parent; margins: 20 }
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
        Rectangle {   // its own client cannot run here; a community client plays it
            visible: page.rescued
            width: parent.width
            height: rescueText.implicitHeight + 40
            radius: Theme.radius
            color: Theme.fade(Theme.good, 0.16)
            border.color: Theme.good
            Text {
                id: rescueText
                anchors { fill: parent; margins: 20 }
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
            height: unsupportedText.implicitHeight + 40
            radius: Theme.radius
            color: Theme.fade(page.game.unsupported ? Theme.bad : Theme.warn, 0.2)
            border.color: page.game.unsupported ? Theme.bad : Theme.warn
            Text {
                id: unsupportedText
                anchors { fill: parent; margins: 20 }
                text: (page.game.unsupported
                       ? qsTr("Unsupported on this console. %1").arg(page.game.unsupported) : "")
                      || page.game.warning
                      || (page.game.driveDisconnected ? "Storage drive disconnected — reconnect " + (page.game.storageName || "the drive") + " to play." : "")
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                wrapMode: Text.WordWrap
            }
        }
        Column {   // install progress
            visible: !!page.job
            width: parent.width
            spacing: 10
            Text {
                text: page.job ? page.job.stage + (page.job.progress >= 0 ? "  " + Math.round(page.job.progress * 100) + "%" : "")
                                 + (page.job.rate > 0 ? "  ·\u00a0" + Format.bytes(page.job.rate) + "/s" : "") : ""
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textBody
            }
            ProgressStrip { width: parent.width; height: 10; value: page.job ? page.job.progress : 0 }
        }
    }
    MenuList {
        id: actions
        // As many rows as there are actions, shrunk (to a floor that still
        // holds a subtitle) when there are more than the full size fits.
        readonly property real room: page.height - page.contentTop - page.bottomRoom
        readonly property int rows: Math.max(1, page.actionItems.length)
        // On the panel (in PageArt, so placed by its coordinates: the art fills the page).
        x: actionsPanel.x + 24
        y: actionsPanel.y + 24
        width: actionsPanel.width - 48
        backed: false   // actionsPanel is its panel
        rowHeight: Math.max(64, Math.min(84, Math.floor((room - spacing * (rows - 1)) / rows)))
        height: Math.min(implicitHeight, room)
        interactive: contentHeight > height
        clip: true
        focus: true
        items: page.actionItems
    }

    ConfirmDialog { id: confirm; anchors.fill: parent; returnFocus: actions }
    OptionsSheet { id: more; anchors.fill: parent; title: page.game.title || ""; returnFocus: actions }
    OptionsSheet { id: savesSheet; anchors.fill: parent; returnFocus: actions }

    HintBar {
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin; bottomMargin: 56 }
        hints: [{ button: "a", text: "Select" }, { button: "y", text: "More" }, { button: "b", text: "Back" }]
    }
}
