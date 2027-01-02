import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Window
import Mudos

Window {
    id: home
    // Set before the first frame, including before the daemon replies.
    property bool desktopSession: false
    property bool modeKnown: false
    property bool yieldedToGame: false
    onClosing: (close) => { if (Ui.desktopMode) Qt.quit() }
    visible: true
    visibility: Window.FullScreen
    width: 1920
    height: 1080
    color: Theme.background
    title: "Mudos"

    // ---- console state ----------------------------------------------------
    readonly property var running: Backend.running
    readonly property string runningId: running && running.gameId ? running.gameId : ""
    readonly property var runningGame: { Backend.games.revision; return runningId ? Backend.games.get(runningId) : ({}) }
    property bool canSuspend: true
    property bool canHibernate: false
    property var perfOverlay: ({ installed: false, level: 0, liveLevel: 0, levels: [] })
    readonly property int perfLiveLevel: perfOverlay && perfOverlay.liveLevel !== undefined ? perfOverlay.liveLevel : 0
    // A game's own level, or the console's: the same choice in the Guide and on
    // the game's page. `game`: perfoverlay.game's answer. pick("default" or a level).
    function perfChoice(game, pick) {
        return { value: perfLevelName(game && game.effective !== undefined ? game.effective : perfLiveLevel),
                 current: game ? String(game.level) : "default",
                 options: [{ value: "default", text: qsTr("Same as Settings"), detail: game && game.level === "default" ? perfLevelName(game.effective) : "" }]
                     .concat([0, 1, 2, 3, 4].map(l => ({ value: String(l), text: perfLevelName(l) }))),
                 pick: v => pick(v === "default" ? v : parseInt(v)) }
    }
    function perfLevelName(lvl) {
        if (lvl === undefined && Busy.on("overlay")) return Busy.text("overlay")
        const id = lvl !== undefined ? lvl : perfLiveLevel
        const list = (perfOverlay && perfOverlay.levels) || []
        const found = list.find(x => x.id === id)
        return found ? found.name : ["Off", "FPS", "Compact", "Detailed", "Full"][id] || "Off"
    }
    function loadPerfOverlay() {
        Backend.call("perfoverlay.status", {}, (r, err) => { if (!err && r) home.perfOverlay = r })
    }
    // The stores asked again: the reply only says that they are being asked.
    function refreshStores() {
        if (Busy.run("refresh", qsTr("Refreshing your games…"), "library.refresh", {}, null))
            toast(qsTr("Refreshing your games…"), "info")
    }
    function setFavourite(game) {
        Busy.run("favourite:" + game.id, game.favourite ? qsTr("Removing from favourites…") : qsTr("Adding to favourites…"),
                 "library.setFavourite", { gameId: game.id, favourite: !game.favourite })
    }
    // Sleep, restart, turn off: said at once, as the console takes a moment.
    // No time limit: a sleep is only answered once it wakes.
    function power(method) {
        if (method === "desktop.exit") { Qt.quit(); return }
        const said = method === "system.sleep" ? qsTr("Going to sleep…") : method === "system.restart" ? qsTr("Restarting…") : qsTr("Turning off…")
        const id = Busy.begin("power", said, { limit: Infinity })
        if (!id) return
        const sleep = method === "system.sleep"
        toast(said, "info", "", sleep ? "sleep" : "power-off", sleep ? 1500 : 8000)
        // Its sound is under way before the console goes, when there is one.
        powerSoon.interval = Sounds.lead(sleep ? "sleep" : "power-off", 300)
        powerSoon.go = () => Busy.call("power", id, method, {}, null, { limit: Infinity })
        powerSoon.restart()
    }
    Timer { id: powerSoon; property var go: null; onTriggered: go() }
    // Frame generation's multiplier, from a Guide: done(its new status).
    function nextMultiplier(fg, done) {
        if (!frameGenActive(fg)) {
            if (fg && fg.reason) toast(fg.reason, "bad")
            else guideMenu.askRestart(() => restartWithFrameGen(fg))
            return
        }
        const l = fg.multipliers
        Busy.run("framegen", qsTr("Changing…"), "framegen.set",
                 { multiplier: l[(l.indexOf(fg.running.settings.multiplier) + 1) % l.length] }, r => {
                     if (r && r.running) home.toast(qsTr("Post-processing: %1 times").arg(Format.number(r.running.settings.multiplier)), "info")
                     if (done) done(r)
                 })
    }
    function cyclePerfOverlay() {
        Busy.run("overlay", qsTr("Changing…"), "perfoverlay.cycle", {}, r => {
            if (r) { home.perfOverlay = r; home.toast("Performance overlay: " + home.perfLevelName(r.liveLevel), "info") }
        })
    }
    property var gamepadProfiles: [
        { id: "gamepad", name: "Gamepad", mode: "gamepad", builtin: true, leftStick: "none", rightStick: "none", relativeMouse: false, mouseSpeed: 1200, bindings: {} },
        { id: "kbm", name: qsTr("Keyboard and mouse"), mode: "kbm", builtin: true, leftStick: "wasd", rightStick: "mouse", relativeMouse: true, mouseSpeed: 1200,
          bindings: { a: "key:space", b: "key:Control_L", x: "key:r", y: "key:e", lb: "key:Shift_L", rb: "key:Tab", lt: "mouse:3", rt: "mouse:1",
                      l3: "key:Shift_L", r3: "mouse:2", start: "key:Escape", select: "key:m", up: "key:Up", down: "key:Down", left: "key:Left", right: "key:Right" } },
    ]
    property string activeGamepadProfileId: "gamepad"
    property var activeGamepadProfile: gamepadProfiles[0]
    function loadGamepadProfiles() {
        Backend.call("gamepad.profiles", {}, (r, err) => {
            if (!err && r && r.profiles && r.profiles.length) home.gamepadProfiles = r.profiles
        })
    }
    function applyGamepadProfile(prof) {
        const p = prof || home.gamepadProfiles[0]
        home.activeGamepadProfile = p
        home.activeGamepadProfileId = p.id || "gamepad"
        Gamepad.profile = p
    }
    readonly property bool managedLauncherRunning: runningId.startsWith("system:")
        && (runningId.endsWith("-launcher") || runningId.endsWith("-client"))
    readonly property bool clientSignInRunning: runningId.startsWith("system:") && runningId.endsWith("-client")
    property var gameControls: null     // the running game's own, as saved (gamepad.game)
    function loadGameControls() {
        const id = runningId
        if (id && !managedLauncherRunning) Backend.call("gamepad.game", { gameId: id }, (r, err) => { if (!err && id === home.runningId) home.gameControls = r })
    }
    function rememberGameControls(result) {
        if (managedLauncherRunning || result.gameId !== runningId || !result.profile) return
        // Store the current game's newly saved choice alongside the runtime state.
        // (`edited`: what was just mapped, which may not be what it starts with.)
        gameControls = result
        const now = result.edited || result.profile
        if (announcedPointer) profileBeforePointer = now
        applyGamepadProfile(now)
    }
    function openGameControls() { guideMenu.openSubPanel("controls") }
    // The two things a game can see. The change is for now; the Guide can keep it.
    function inputTypeName(type) { return type === "kbm" ? qsTr("Keyboard and mouse") : qsTr("Gamepad") }
    function gamepadModeName() { return inputTypeName(activeGamepadProfile && activeGamepadProfile.mode) }
    function cycleGamepadMode() { useInputType(activeGamepadProfile && activeGamepadProfile.mode === "gamepad" ? "kbm" : "gamepad") }
    function useInputType(type) {
        if (managedLauncherRunning) return
        // With what was mapped for it in this game, if anything.
        const own = gameControls && gameControls.byType && gameControls.byType[type]
        takeGamepadProfile(own || gamepadProfiles.find(p => p.id === type))
    }
    function takeGamepadProfile(next) {
        if (announcedPointer) profileBeforePointer = next
        home.applyGamepadProfile(next)
        home.toast(qsTr("Input type: %1").arg(inputTypeName(next.mode)), "info")
    }
    property bool guideOpen: false
    onGuideOpenChanged: Sounds.play(guideOpen ? "guide-open" : "guide-close")
    property bool overlayPowerOpen: false
    property bool overlayKeyboardOpen: false
    property bool homeKeyboardOpen: false
    // The Home keyboard types into the shell's own text field that had the
    // focus, not through XTest: at Home the X focus is the shell, so XTest
    // keys came back as gamepad keys and Done pressed itself (v1 review P1-5).
    property var homeKbTarget: null
    onHomeKeyboardOpenChanged: {
        const t = homeKbTarget
        if (!homeKeyboardOpen && t && typeof t.forceActiveFocus === "function")
            Qt.callLater(() => { if (!home.homeKeyboardOpen) t.forceActiveFocus() })
    }
    function homeKbEditable(t) {
        return !!t && typeof t.insert === "function" && t.cursorPosition !== undefined && !t.readOnly
    }
    function homeKbType(text) {
        const t = home.homeKbTarget
        if (!Gamescope.shellFocused()) { Gamescope.fakeText(text); return }
        if (!homeKbEditable(t)) return
        if (t.selectedText) t.remove(t.selectionStart, t.selectionEnd)
        t.insert(t.cursorPosition, text)
    }
    function homeKbBackspace() {
        const t = home.homeKbTarget
        if (!Gamescope.shellFocused()) { Gamescope.fakeTapKey(0xff08); return }
        if (!homeKbEditable(t)) return
        if (t.selectedText) t.remove(t.selectionStart, t.selectionEnd)
        else if (t.cursorPosition > 0) t.remove(t.cursorPosition - 1, t.cursorPosition)
    }
    function homeKbEnter() {
        const t = home.homeKbTarget
        if (!Gamescope.shellFocused()) { Gamescope.fakeTapKey(0xff0d); return }
        home.homeKeyboardOpen = false
        if (homeKbEditable(t) && typeof t.accepted === "function") t.accepted()
    }
    property var overlayGameLink: null
    // Latch once the game window has actually appeared during this launch, so
    // window teardown on exit never flashes "Starting…" again.
    property bool hasShownGame: false
    readonly property bool isStopping: !!(running && running.state === "stopping")
    // From "Play" until gamescope shows the game itself, the start screen covers
    // everything else; during quit/exit, a clean "Closing…" cover shows instead.
    // Held until the game's window has settled (F21): launchers and splash
    // windows that come and go first are never seen.
    readonly property bool launchCover: runningId !== "" && !hasShownGame && !isStopping && !quitting
        && (Ui.desktopMode || (Gamescope.gameInFront && !Gamescope.gameSettled))
    readonly property bool canCancelLaunch: (startCover || launchCover) && !quitting && !isStopping
    // A desktop compositor sends no gamescope window events. Wait for the
    // process handoff, then give the new window time to map before stepping aside.
    Timer {
        interval: 2000
        running: Ui.desktopMode && home.launchCover && home.running && home.running.state === "running"
        onTriggered: {
            home.yieldedToGame = true
            home.showMinimized()
            home.hasShownGame = true
        }
    }
    function restoreDesktop() {
        yieldedToGame = false
        showFullScreen()
        raise()
        requestActivate()
    }
    function cancelLaunch() {
        if (!canCancelLaunch) return
        ++startAttempt
        launchNext = ""
        endStart()
        if (runningId) quitGame()
        else Backend.call("library.quit", {}, (r, err) => { if (err) toast(err, "bad") })
        toast(qsTr("Launch cancelled"), "info")
    }
    // The game's window changing mid-session (a launcher handing over to the
    // game, a setup window): black until the new one settles, then a fade.
    onLaunchCoverChanged: {
        if (launchCover) {
            Gamepad.target = home
            Gamepad.passthrough = false
            startShield.forceActiveFocus()
        } else if (runningId && !guideOpen && !overlayPowerOpen && !overlayKeyboardOpen && !quitting && !isStopping) {
            Gamepad.target = null
            Gamepad.passthrough = true
        }
    }
    onSwitchCoverChanged: console.info("cover: switch", switchCover, "settled", Gamescope.gameSettled)
    readonly property bool switchCover: !Ui.desktopMode && runningId !== "" && Gamescope.gameInFront && hasShownGame && !isStopping && !quitting
        && Gamescope.gameShown && !Gamescope.gameSettled
    // Quit chosen: the cover goes up at once, over the game while it closes
    // (B18: a game that takes its grace to close showed and played on).
    property bool quitting: false
    readonly property bool stopCover: runningId !== "" && (quitting
        || !Ui.desktopMode && Gamescope.gameInFront && !Gamescope.gameShown && (isStopping || (hasShownGame && !managedLauncherRunning)))
    // Gamescope draws the overlay window above the game: the Guide, quick menus, power, keyboard, or splash.
    readonly property bool overlayShown: !Ui.desktopMode && (guideOpen || overlayPowerOpen || overlayKeyboardOpen
        || !!overlayGameLink || launchCover || stopCover || transitionCover.opacity > 0)
    onOverlayShownChanged: Gamescope.setOverlayShown(overlay, overlayShown)
    Connections {
        target: Gamescope
        function onGameSettledChanged() {
            const firstShow = !home.hasShownGame
            if (!Ui.desktopMode && Gamescope.gameSettled && home.runningId !== "") {
                home.hasShownGame = true
                // Only Battle.net's first window is its login form. Ubisoft
                // Connect shows a splash and its updater first: a keyboard
                // opened over those held the controller while nothing could
                // be typed. There, Guide + X opens it when the form is up.
                if (firstShow && home.clientSignInRunning) {
                    if (home.runningId === "system:battlenet-client") {
                        Qt.callLater(() => {
                            if (home.clientSignInRunning && !home.guideOpen && !home.overlayPowerOpen
                                && !home.overlayGameLink && !home.overlayKeyboardOpen) {
                                home.openOverlayKeyboard()
                            }
                        })
                    } else if (home.runningId === "system:ubisoft-client") {
                        // The daemon clicks Connect's email field once its form is up
                        // (it takes keys only after a click) and sends launcher.keyboard.
                        home.toast(qsTr("The keyboard opens when the sign-in form is ready. Guide + X opens it any time."), "info")
                    } else {
                        home.toast(qsTr("Guide + X opens the keyboard when the sign-in form is ready."), "info")
                    }
                }
            }
        }
    }

    function jobFor(gameId) {
        const jobs = Backend.jobs
        for (let i = jobs.length - 1; i >= 0; i--)
            if (jobs[i].gameId === gameId && (jobs[i].state === "queued" || jobs[i].state === "running"))
                return jobs[i]
        return null
    }
    // Over a game (the Guide's sheets included: they are in the overlay
    // window, and this one is behind the game) a toast goes to the notifier
    // window gamescope draws above everything; on the console's own home
    // window it would never be seen (OBS-09: Controls errors went unseen).
    function toast(text, kind, artwork, sound, hold) {
        const overGame = runningId !== "" && Gamescope.available && (Gamescope.gameInFront || guideOpen)
        ;(overGame ? gameToasts : toasts).show(text, kind || "info", artwork, sound, hold)
    }
    // Stopping a download for good is always asked first (`dialog`: the
    // page's ConfirmDialog). Pause, which keeps what arrived, is offered beside it.
    DownloadActions { id: downloadActions; run: Busy.run }
    function cancelDownload(dialog, job) { downloadActions.cancel(dialog, job) }
    function pauseDownload(dialog, job) { downloadActions.pause(dialog, job) }
    // Nobody signed in to any store: there is nothing to install yet, so an
    // empty screen points at the sign-in instead of at Ready to install.
    readonly property bool signedOut: Ui.nobodySignedIn(Backend.providers)
    readonly property string firstStep: signedOut ? qsTr("Sign in") : qsTr("Owned")
    readonly property string firstStepLine: signedOut ? qsTr("Sign in to a store to see your games.")
                                                      : qsTr("Games you own are in Owned.")
    function takeFirstStep() {
        if (signedOut) push(Qt.resolvedUrl("AccountsPage.qml"), { shell: home })
        else showTab(2)
    }
    function gameImage(id) {
        const g = id && Backend.games.get(id)
        return g && g.art && (g.art.icon || g.art.cover || g.art.landscape || g.art.hero)
    }
    // Friends on every network (social.overview), kept current for Tools and the Guide.
    property var social: ({ networks: [], friends: [], unread: 0, ready: false })
    readonly property int friendsOnline: (social.friends || []).filter(f => f.state === "ingame" || f.state === "online").length
    function loadSocial() {
        Backend.call("social.overview", {}, (r, err) => { if (!err) home.social = r })
        if (Ui.desktopMode) Backend.call("social.watch", { on: true })
    }
    function openSocial() {
        if (runningId !== "") {
            if (!guideOpen) openGuide()
            guideMenu.openSubPanel("friends")
            return
        }
        if (Theme.panes) { openArea("friends"); return }
        stack.pop(null)
        if (homePage) homePage.showTab(4)     // the Friends space
        else push(Qt.resolvedUrl("SocialPage.qml"), { shell: home })
    }
    // The running game's achievements, for the guide's entry (shown only when
    // it has some) and its panel.
    property var runningAchievements: null
    function loadRunningAchievements() {
        runningAchievements = null
        const id = runningId
        if (id) Backend.call("achievements.forGame", { gameId: id }, (r, err) => {
            if (!err && home.runningId === id) home.runningAchievements = r
        })
    }
    function achievementsLine() {
        const a = runningAchievements
        return a && a.total ? a.unlocked + " of " + a.total + " unlocked" : ""
    }
    property var emulatorRows: []
    function refreshEmulatorSettings() {
        const id = runningId
        if (id) Backend.call("library.emulatorSettings", { gameId: id }, (r, err) => {
            if (!err && id === home.runningId) home.emulatorRows = r
        })
    }
    function openEmulatorSettings() { guideMenu.openSubPanel("emulator") }
    function openAchievements() {
        if (runningId === "") return
        if (!guideOpen) openGuide()
        guideMenu.openSubPanel("achievements")
    }
    function openQuickSettings() {
        if (updateScreen.visible) return
        if (runningId !== "") {
            if (!guideOpen) openGuide()
            guideMenu.openSubPanel("quickSettings")
            return
        }
        openHomeQuick()
    }
    // A friend's news: over the game while one is in front, else on the console.
    function socialToast(p) {
        const inGame = runningId !== "" && Gamescope.gameInFront && Gamescope.available
        let text = p.text
        if (inGame && (p.kind === "message" || p.kind === "invite")) text += "\u00a0\u00a0\u00a0 Guide › Friends"
        const kind = p.kind === "invite" || p.kind === "achievement" ? "good" : "info"
        const friend = p.key && (social.friends || []).find(f => f.key === p.key)
        const image = p.icon || (friend && friend.avatar) || ""
        const sound = p.kind === "achievement" ? (p.rare ? "achievement-rare" : "achievement") : "toast-friend"
        if (inGame) gameToasts.show(text, kind, image, sound)
        else toasts.show(text, kind, image, sound)
    }
    // ---- Volume keys (a handheld's own buttons) -----------------------------
    // Each press steps the volume 5 %; held, it repeats. Presses while the
    // daemon answers the last are added up and sent as one, so a fast run of
    // presses never lags; the display shows where it is going at once.
    property int volumeLevel: -1          // -1: not yet read
    property bool volumeMuted: false
    property bool volumeBusy: false
    property int volumeTarget: -1
    property string volumeHeld: ""
    function showVolume() {
        const overGame = runningId !== "" && Gamescope.available && (Gamescope.gameInFront || guideOpen)
        ;(overGame ? gameVolumeOsd : homeVolumeOsd).show(volumeLevel, volumeMuted)
    }
    function volumeKey(key, down) {
        if (!down) { if (volumeHeld === key) volumeHeld = ""; return }
        if (key === "mute") {
            volumeMuted = !volumeMuted
            if (volumeLevel >= 0) showVolume()
            Backend.call("system.setMuted", { muted: volumeMuted }, (r, e) => {
                if (!e && r) { home.volumeMuted = r.muted; if (r.volume !== undefined) home.volumeLevel = Math.min(100, r.volume) }
                home.showVolume()
            })
            return
        }
        volumeHeld = key
        volumeRepeat.interval = 400
        volumeRepeat.restart()
        stepVolume(key === "volume_up" ? 5 : -5)
    }
    function stepVolume(delta) {
        if (volumeLevel < 0) {   // read it first, then step
            if (volumeBusy) return
            volumeBusy = true
            Backend.call("system.audioStatus", {}, (r, e) => {
                home.volumeBusy = false
                if (e || !r || !r.available) return
                home.volumeLevel = Math.min(100, r.volume); home.volumeMuted = r.muted
                home.stepVolume(delta)
            })
            return
        }
        // A step up unmutes, as a volume key does everywhere else.
        if (delta > 0 && volumeMuted) {
            volumeMuted = false
            Backend.call("system.setMuted", { muted: false }, () => {})
        }
        volumeLevel = Math.max(0, Math.min(100, Math.round((volumeLevel + delta) / 5) * 5))
        volumeTarget = volumeLevel
        showVolume()
        sendVolume()
    }
    function sendVolume() {
        if (volumeBusy || volumeTarget < 0) return
        const level = volumeTarget
        volumeTarget = -1
        volumeBusy = true
        Backend.call("system.setVolume", { volume: level }, (r, e) => {
            home.volumeBusy = false
            if (e) { home.volumeLevel = -1; return }
            if (home.volumeTarget >= 0) home.sendVolume()
        })
    }
    Timer {
        id: volumeRepeat
        repeat: true
        onTriggered: {
            if (!home.volumeHeld) { stop(); return }
            interval = 120
            home.stepVolume(home.volumeHeld === "volume_up" ? 5 : -5)
        }
    }

    // A failure the player can act on: in full, until dismissed (not a toast that fades).
    function notice(title, body) { notices.show(title, body) }
    function reviewRemoteKey(request) { remoteKeys.open(request) }
    Connections {
        target: Busy
        function onMessage(text, kind) { home.toast(text, kind) }
    }
    function gameTitle(gameId) { const g = gameId ? Backend.games.get(gameId) : null; return g && g.title ? g.title : "The game" }
    // One of the top-level spaces (0 Home, 1 Library, 2 Available, 3 Store, 4 Friends, 5 System; see HomePage).
    function showTab(i) { stack.pop(null); if (homePage) homePage.showTab(i) }
    // The areas of the main bar (Panes.areas), which a hard-edged screen has on
    // top whatever is open. From the in-game menu they are reached with the
    // game still there, stopped: Guide goes back to it.
    // `passing`: on the way along the bar (the bumpers), where Search waits
    // for A: its keyboard would stop them there.
    property var tabsHome: null
    function openArea(where, passing) {
        if (runningId !== "" && guideOpen) {
            closeGuide(true)
            Gamescope.gameInFront = false
            Qt.callLater(focusContent)
        }
        stack.pop(null)
        if (!homePage) return
        if (where === "search") homePage.search(passing)
        else if (tabsHome && tabsHome.openZone) tabsHome.openZone(where, passing)
        else if (where === "apps") stack.push(Qt.resolvedUrl("AppsPage.qml"), { shell: home })
        else if (where === "downloads") openDownloads()
        else if (where === "power") openPowerMenu()
        else showTab(({ home: 0, installed: 1, owned: 2, store: 3, friends: 4, settings: 5 })[where])
    }
    function openDownloads() {
        if (runningId !== "" && guideOpen) { closeGuide(true); Gamescope.gameInFront = false }
        if (tabsHome && tabsHome.openZone) {
            stack.pop(null)
            tabsHome.openZone("downloads")
            return
        }
        const at = stack.currentItem
        if (at && at.zone === "downloads") return
        push(Qt.resolvedUrl("DownloadsPage.qml"), { shell: home })
    }
    function stepArea(from, by) {
        const to = Nav.beside(from, by)
        if (to) openArea(to, true)
        else Sounds.play("edge")
    }
    // The bumpers, from anywhere on a hard-edged screen.
    function bumper(by) {
        const at = stack.depth > 1 ? stack.currentItem : homePage
        if (!at || !at.zone || at.busyScreen || topModal(home) || Ui.modals.length || quickOpen || homeKeyboardOpen || startCover) return
        stepArea(Ui.onBlade ? homePage.zone : at.zone, by)      // (on a blade, from that one)
    }
    Binding { target: Ui; property: "bladeZone"; value: homePage ? homePage.zone : "" }
    Connections { target: Nav; function onTurned(by) { if (stack.depth === 1 || Ui.onBlade) home.bumper(by) } }   // (a page over the blades is left first)
    // One category of Settings, at one of its rows; elsewhere, its page.
    function openSettings(key, row) {
        if (Theme.panes && homePage && !stack.find(p => p && p.busyScreen)) {
            stack.pop(null)
            homePage.openSettings(key, row)
            return
        }
        const entry = Panes.settings.find(p => p.key === key)
        if (entry) push(Qt.resolvedUrl(entry.page), { shell: home })
    }
    function openCompanion() {
        // (Not while the console is being set up: one page for the one thing.)
        if (Theme.panes && !stack.find(p => p && p.busyScreen)) openSettings("remote")
        else push(Qt.resolvedUrl("CompanionPage.qml"), { shell: home })
    }

    // Asked to start and not answered yet (saves coming down, a prefix made):
    // a second press must not ask again. The start screen is up from the press
    // (startCover) until the game's own state takes it over, or it fails.
    property string startingId: ""
    property bool startCover: false
    property int startAttempt: 0           // an answer or a timer counts only for the start it belongs to
    property bool startSyncing: false      // its saves are on their way first, which can take minutes
    readonly property var coverGame: { Backend.games.revision; return startCover && !runningId ? Backend.games.get(startingId) : runningGame }
    function launch(gameId) {
        const game = Backend.games.get(gameId)
        gameId = game.partnerGameId || gameId
        if (runningId === gameId) {
            if (Ui.desktopMode) {
                yieldedToGame = true
                showMinimized()
            }
            else resumeGame()
            return
        }
        if (runningId) { askSwitch(gameId); return }
        if (startingId) return
        savesChoiceId = ""
        coverStart(gameId)
        const attempt = startAttempt
        Backend.call("library.launch", { gameId: gameId }, function (result, error) {
            if (home.startAttempt !== attempt || home.startingId !== gameId) return    // given up on
            home.endStart()
            if (error && home.savesChoiceId !== gameId) notice(gameTitle(gameId) + " did not start", error)
        })
    }
    // Another game is open: closed first, if the player says so, and this one
    // starts as soon as that one is gone.
    property string launchNext: ""
    function askSwitch(gameId) {
        if (quitting || isStopping) return
        const next = gameTitle(gameId)
        quitConfirm.returnFocus = home.activeFocusItem
        quitConfirm.ask(qsTr("%1 is already open. Close it and launch %2?").arg(gameTitle(runningId)).arg(next),
                        qsTr("Anything you have not saved in the game is lost."),
                        qsTr("Close and launch %1").arg(next), () => { launchNext = gameId; switchPatience.restart(); quitGame() })
    }
    Timer {     // it would not close: what was waiting for it is off
        id: switchPatience
        interval: 60000
        onTriggered: if (home.launchNext) {
            home.toast(qsTr("%1 did not close, so %2 was not started.").arg(home.gameTitle(home.runningId)).arg(home.gameTitle(home.launchNext)), "bad")
            home.launchNext = ""
        }
    }
    function coverStart(gameId, syncing) {
        ++startAttempt
        startSyncing = !!syncing
        startingId = gameId
        startCover = true
        startShield.forceActiveFocus()
        startPatience.restart()
    }
    function endStart() {
        startPatience.stop()
        startGiveUp.stop()
        startingId = ""
        dropStartCover()
    }
    function dropStartCover() {
        if (!startCover) return
        startCover = false
        if (!runningId) focusContent()
    }
    // No word at all after the press: ask whether it is starting before the
    // cover comes down, so Play is not offered over a game on its way.
    Timer {
        id: startPatience
        interval: Busy.patience
        onTriggered: {
            const attempt = home.startAttempt
            if (!home.startingId || home.runningId) return
            startGiveUp.restart()
            Backend.call("library.running", {}, (r, e) => {
                if (home.startAttempt !== attempt || !home.startingId || home.runningId || r && r.gameId) return
                startGiveUp.stop()
                if (home.startSyncing) startPatience.restart()      // it answers, so the saves are still coming
                else home.startFailed()
            })
        }
    }
    Timer { id: startGiveUp; interval: 10000; onTriggered: if (home.startingId && !home.runningId) home.startFailed() }
    function startFailed() {
        const title = gameTitle(startingId)
        endStart()
        notice(qsTr("%1 did not start").arg(title), qsTr("The console did not answer in time. Try again in a moment."))
    }
    // Saves changed here and on the server since the last sync, found as
    // the game was starting: which to keep is asked, then it starts.
    property string savesChoiceId: ""
    function chooseSaves(p) {
        savesChoiceId = p.gameId
        endStart()      // the question, not the start screen; its own launch follows the answer
        askChoice(p.title + ": saves changed in two places", {
            label: "Which saves should " + p.title + " start with?", current: "",
            choices: [{ value: "cloud", text: "Use " + p.service + "'s saves", detail: "This console's are kept aside" },
                      { value: "local", text: "Keep this console's saves", detail: "Replaces " + p.service + "'s" }],
            pick: (keep) => {
                // The start screen again, over the sync that comes first.
                const again = () => { home.startingId = ""; home.savesChoiceId = ""; launch(p.gameId) }
                home.coverStart(p.gameId, true)
                const attempt = home.startAttempt
                Backend.call("saves.resolve", { gameId: p.gameId, keep: keep }, (r, err) => {
                    if (home.startAttempt !== attempt || !home.startingId) return    // given up on
                    if (!err) { again(); return }
                    home.savesChoiceId = ""
                    home.endStart()
                    notice(p.title + ": saves did not sync", err)
                })
            }
        })
    }
    // Installing a game that a PC port or recompilation also plays asks which:
    // the game itself (its emulator, or the PC game) or one of the ports.
    function xboxGamertag() {
        const x = Backend.providers.find(p => p.id === "xodus")
        return x && x.account && x.account.name ? x.account.name : ""
    }
    function openXboxLinkPage(providerObj, onLinked) {
        if (!providerObj || !providerObj.xboxLink || !providerObj.xboxLink.linkUrl) {
            if (onLinked) onLinked()
            return
        }
        const tag = xboxGamertag()
        const heading = tag ? qsTr("Link Xbox (%1) to %2").arg(tag).arg(providerObj.name)
                            : qsTr("Link Xbox account to %1").arg(providerObj.name)
        const page = push(Qt.resolvedUrl("GameLinkPage.qml"), {
            shell: home,
            url: providerObj.xboxLink.linkUrl,
            pageTitle: heading,
            customBackHint: onLinked ? qsTr("Continue") : qsTr("Back"),
            xboxLinkProvider: providerObj.id,
            xboxLinkProviderName: providerObj.name,
            xboxLinkProbeScript: providerObj.xboxLink.probeScript || "",
            xboxLinkInstructions: providerObj.xboxLink.instructions || "",
        })
        if (page) {
            page.onBackOverride = () => {
                const verified = !!page.xboxLinkVerified
                pop(page)
                if (verified && onLinked) onLinked()
            }
        }
    }
    function openPartnerLinkPage(launcherId, launcherName, url, onDone) {
        if (!url) { if (onDone) onDone(); return }
        const tag = xboxGamertag()
        const heading = tag ? qsTr("Link Xbox (%1) to %2").arg(tag).arg(launcherName)
                            : qsTr("Link Xbox account to %1").arg(launcherName)
        const page = push(Qt.resolvedUrl("GameLinkPage.qml"), {
            shell: home,
            url: url,
            pageTitle: heading,
            customBackHint: onDone ? qsTr("Continue to %1").arg(launcherName) : qsTr("Back"),
        })
        if (page) {
            page.onBackOverride = () => {
                pop(page)
                if (launcherId) Backend.call("library.markPartnerSetup", { provider: launcherId })
                if (onDone) onDone()
            }
        }
    }
    function startPartnerInstall(gameId) { sendInstall(gameId, {}) }
    // B32: a game whose download needs its store's runtime (Battle.net)
    // continues by itself once that runtime is signed in (within 15 minutes).
    property var afterClientSignIn: null
    Connections {
        target: Backend
        function onProvidersChanged() {
            const w = home.afterClientSignIn
            if (!w) return
            if (Date.now() - w.at > 15 * 60 * 1000) { home.afterClientSignIn = null; return }
            const p = Backend.providers.find(x => x.id === w.provider)
            if (p && p.client && p.client.signedIn) {
                home.afterClientSignIn = null
                install(w.gameId)
            }
        }
    }
    function promptNativePartnerClient(providerObj, title, gameId) {
        const seeded = !!(providerObj.client && providerObj.client.seeded)
        askChoice(title || "", {
            label: qsTr("Finish %1 setup").arg(providerObj.name),
            note: seeded
                  ? qsTr("%1's runtime is set up once on this console. Your sign-in from the USB stick is used: it opens, signs in and closes by itself, then the download starts.").arg(providerObj.name)
                  : (providerObj.client && providerObj.client.why)
                  || qsTr("Sign in to %1's runtime once so Mudos can download and launch games automatically.").arg(providerObj.name),
            current: "client",
            choices: [{
                value: "client",
                noCheck: true,
                text: qsTr("Sign in to %1 runtime").arg(providerObj.name),
                subtitle: qsTr("Opens once; closes automatically when signed in"),
            }],
            pick: () => {
                home.afterClientSignIn = gameId ? { provider: providerObj.id, gameId: gameId, at: Date.now() } : null
                Busy.run("client:" + providerObj.id, qsTr("Opening %1…").arg(providerObj.name),
                         "library.clientSignIn", { provider: providerObj.id }, null, {
                    recheck: finish => home.recheckRunning(finish),
                    failed: err => {
                        home.afterClientSignIn = null
                        notice(qsTr("%1 setup failed").arg(providerObj.name), err)
                    } })
            }
        })
    }
    function installPartner(gameId, skipLinkCheck) {
        if (installBusy(gameId) || jobFor(gameId)) return
        const g = Backend.games.get(gameId)
        if (g.partnerAccountFlow || g.partnerNativeInstall || g.partnerGuidedInstall) {
            const p = Backend.providers.find(x => x.id === g.partnerLauncher)
            if (!p) { notice(qsTr("%1 cannot be installed").arg(g.title || ""), qsTr("Provider unavailable.")); return }
            const accountSignedIn = !!(p.account || g.partnerAccountSignedIn)
            const xboxLinked = !!((p.xboxLink && p.xboxLink.linked) || g.partnerXboxLinked)
            const clientReady = !!((p.client && p.client.signedIn) || g.partnerClientReady)
            if (!accountSignedIn) {
                push(Qt.resolvedUrl("SignInPage.qml"), {
                    shell: home,
                    provider: p,
                    onSignedIn: () => home.installPartner(gameId),
                })
                return
            }
            if (!skipLinkCheck && !xboxLinked && p.xboxLink) {
                const tag = xboxGamertag()
                const guide = p.xboxLink.instructions || ""
                const note = tag
                    ? qsTr("Your %1 account is signed in, but %2 is not linked yet. %3").arg(p.name).arg(tag).arg(guide)
                    : qsTr("Your %1 account is signed in, but your Xbox account is not linked yet. %2").arg(p.name).arg(guide)
                askChoice(g.title || "", {
                    label: qsTr("Link Xbox to %1").arg(p.name),
                    note: note.trim(),
                    current: "link",
                    choices: [
                        { value: "link", noCheck: true,
                          text: qsTr("Link Xbox account now"),
                          subtitle: qsTr("Open %1 Connections in Mudos and verify automatically").arg(p.name) },
                        { value: "skip", noCheck: true,
                          text: qsTr("Continue anyway"),
                          subtitle: qsTr("Use if Xbox is already linked to %1").arg(p.name) },
                    ],
                    pick: (choice) => {
                        if (choice === "link")
                            openXboxLinkPage(p, () => installPartner(gameId))
                        else
                            installPartner(gameId, true)
                    }
                })
                return
            }
            if (!clientReady) {
                promptNativePartnerClient(p, g.title, gameId)
                return
            }
            installGame(gameId)
            return
        }
        if (!g.partnerNeedsSetup) {
            startPartnerInstall(gameId)
            return
        }
        const launcher = Format.providerName(g.partnerLauncher)
        const tag = xboxGamertag()
        const note = tag
            ? qsTr("Game Pass titles on %1 need your Xbox account (%2) linked. Choose Sign in with Xbox in %1, or link accounts first.").arg(launcher).arg(tag)
            : qsTr("Game Pass titles on %1 need a linked Xbox account. Choose Sign in with Xbox in %1, or link accounts first.").arg(launcher)
        const choices = [{
            value: "install",
            noCheck: true,
            text: g.partnerReady ? qsTr("Open %1 & install").arg(launcher)
                                 : qsTr("Set up %1 & install").arg(launcher),
            subtitle: g.partnerReady
                ? qsTr("Opens %1 directly — sign in with Xbox, then install %2").arg(launcher).arg(g.title)
                : qsTr("Sets up %1 right here, then opens %2").arg(launcher).arg(g.title),
        }]
        if (g.partnerLinkUrl) {
            choices.push({
                value: "link",
                noCheck: true,
                text: qsTr("Link Xbox account first"),
                subtitle: qsTr("Connect Xbox to %1 in the console browser, then continue").arg(launcher),
            })
        }
        askChoice(g.title || "", {
            label: qsTr("Install with %1").arg(launcher),
            note: note,
            current: "install",
            choices: choices,
            pick: (choice) => {
                if (choice === "link")
                    openPartnerLinkPage(g.partnerLauncher, launcher, g.partnerLinkUrl, () => startPartnerInstall(gameId))
                else
                    startPartnerInstall(gameId)
            }
        })
    }
    // Installing, from the press: the game's row (or card) is busy under this
    // name until its download shows, a question opens or it fails.
    // One question at a time: another game's answer coming in while one is open
    // waits its turn (it replaced the first one, whose game was then never installed).
    property var choicesWaiting: []
    function askChoice(title, row) {
        if (installChoice.visible) { choicesWaiting = choicesWaiting.concat([[title, row]]); return }
        Gamepad.closeKeyboards()       // the question needs the controller
        installChoice.title = title
        installChoice.returnFocus = home.activeFocusItem
        installChoice.choose(row)
    }
    function nextChoice() {
        if (installChoice.visible) return      // the same game's next question came first
        if (choicesWaiting.length) {
            const next = choicesWaiting[0]
            choicesWaiting = choicesWaiting.slice(1)
            askChoice(next[0], next[1])
        } else if (!home.activeFocusItem) focusContent()       // what asked is gone
    }
    function installName(gameId) { return "install:" + gameId }
    // What a game's Install says while it is busy; "" when it is not.
    function installBusy(gameId) {
        const g = gameId ? Backend.games.get(gameId) : null
        if (!g || !g.id) return ""
        return Busy.text(installName(gameId)) || Busy.text("client:" + (g.partnerLauncher || g.provider))
    }
    // No answer in time: whether it did start is asked before Install can be
    // pressed again, so it is never started twice.
    function recheckInstall(gameId, finish) {
        Backend.call("library.installState", { gameId: gameId }, (r, e) => finish(!e && !!r && (r.installed || !!r.job || r.opening)))
    }
    function recheckRunning(finish) {
        Backend.call("library.running", {}, (r, e) => finish(!e && !!r && !!r.gameId))
    }
    function beginInstall(gameId) {
        return Busy.begin(installName(gameId), qsTr("Getting ready…"), { recheck: finish => recheckInstall(gameId, finish) })
    }
    function install(gameId) {
        if (installBusy(gameId) || jobFor(gameId)) return
        if (Backend.games.get(gameId).partnerLauncher) { installPartner(gameId); return }
        const own = Backend.providers.find(x => x.id === Backend.games.get(gameId).provider)
        if (own && own.client && own.client.neededToInstall && !own.client.signedIn) {
            promptNativePartnerClient(own, Backend.games.get(gameId).title, gameId)
            return
        }
        const name = installName(gameId), id = beginInstall(gameId)
        // Everything the questions need, asked at once.
        Busy.gather([["ports.forGame", { gameId: gameId }], ["library.builds", { gameId: gameId }], ["storage.list", {}]], (r) => {
            if (!Busy.holds(name, id)) return      // given up on: nothing was started
            const known = { builds: r[1], storage: r[2] }
            const ports = (r[0] || []).filter(p => !p.noBuild)
            if (!ports.length) { installOriginal(gameId, known, id); return }
            Busy.end(name, id)
            const g = Backend.games.get(gameId) || {}
            const pc = !["romm", "emulation"].includes(g.provider)
            askChoice(g.title || "", {
                label: qsTr("Install"), current: "",
                choices: [{ value: "", text: pc ? qsTr("The original game") : qsTr("The original, in its emulator"),
                            detail: Format.bytes(g.downloadSize) }]
                         .concat(ports.map(p => ({ value: p.slug, text: qsTr("%1 (native version)").arg(p.project),
                                                   detail: portKind(p, pc) }))),
                pick: (slug) => { if (slug) installPort(gameId, slug); else installOriginal(gameId, known) }
            })
        })
    }
    function portKind(port, pc) {
        // One download either way: a port on a PC game fetches the game too.
        return port.installed ? qsTr("Installed") : pc ? qsTr("Fetches the game too") : qsTr("Uses your copy")
    }
    // A game with a Linux and a Windows build (Steam) asks which, the one to
    // suggest first: it is what installs when nothing is picked. known: what install()
    // has read already; held: its Busy id, if it is still busy.
    function installOriginal(gameId, known, held) {
        const r = known.builds
        if (!r || !r.builds || r.builds.length < 2) { chooseDrive(gameId, known.storage, "", held); return }
        Busy.end(installName(gameId), held)
        const g = Backend.games.get(gameId) || {}
        const about = { linux: { text: qsTr("Linux version"), detail: qsTr("Runs natively") },
                        windows: { text: qsTr("Windows version"), detail: qsTr("Runs through Proton") } }
        askChoice(g.title || "", {
            label: qsTr("Install which version?"), current: r.chosen || r.builds[0],
            choices: r.builds.map(b => ({ value: b, detail: about[b].detail,
                                          text: b === r.builds[0] && !r.chosen ? qsTr("%1 (recommended)").arg(about[b].text) : about[b].text })),
            pick: (platform) => chooseDrive(gameId, known.storage, platform)
        })
    }
    // One of its builds, chosen already: in place of the one that is installed,
    // on the same drive; else the drive is asked as ever.
    function installBuild(gameId, platform) {
        if (installBusy(gameId) || jobFor(gameId)) return
        if (Backend.games.get(gameId).installedOwn) { sendInstall(gameId, { platform: platform }); return }
        const name = installName(gameId), id = beginInstall(gameId)
        if (!id) return
        Busy.gather([["storage.list", {}]], (r) => { if (Busy.holds(name, id)) chooseDrive(gameId, r[0], platform, id) })
    }
    // The game itself, with no question about versions.
    function installGame(gameId) {
        const pg = Backend.games.get(gameId)
        if (pg.partnerLauncher && !pg.partnerAccountFlow && !pg.partnerNativeInstall && !pg.partnerGuidedInstall) {
            installPartner(gameId); return
        }
        if (jobFor(gameId)) return
        const name = installName(gameId), id = beginInstall(gameId)
        if (!id) return
        Busy.gather([["storage.list", {}]], (r) => { if (Busy.holds(name, id)) chooseDrive(gameId, r[0], "", id) })
    }
    function chooseDrive(gameId, st, platform, held) {
        const ready = st && st.drives ? st.drives.filter(d => d.ready) : []
        const send = (sid, id) => sendInstall(gameId, platform ? { storageId: sid, platform: platform } : { storageId: sid }, id)
        if (ready.length < 2 || st.alwaysAsk === false) { send((st && st.defaultId) || "internal", held); return }
        Busy.end(installName(gameId), held)
        const g = Backend.games.get(gameId) || {}
        askChoice(g.title || "", {
            label: qsTr("Choose install drive"),
            current: st.defaultId || "internal",
            choices: ready.map(d => ({
                value: d.id,
                text: d.default ? qsTr("%1 (Default)").arg(d.name) : d.name,
                detail: qsTr("%1 free").arg(Format.bytes(d.free || 0))
            })),
            pick: (sid) => send(sid)
        })
    }
    // The last part: the daemon is asked to install it. A publisher's launcher
    // opens for some Game Pass games; any other is a download.
    function sendInstall(gameId, params, held) {
        const g = Backend.games.get(gameId)
        const launcher = g.partnerLauncher && !g.partnerNativeInstall ? Format.providerName(g.partnerLauncher) : ""
        const name = installName(gameId), id = held || beginInstall(gameId)
        if (!id) return
        Busy.say(name, id, launcher ? qsTr("Opening %1…").arg(launcher) : qsTr("Starting the download…"))
        Busy.call(name, id, "library.install", Object.assign({ gameId: gameId }, params), (r) => {
            if (!launcher) toast(qsTr("Added to downloads"), "info", gameImage(gameId), "install-start")
            else if (!r || !r.cancelled) toast(qsTr("%1 is open. Finish installing %2 there.").arg(launcher).arg(gameTitle(gameId)), "info", gameImage(gameId))
        }, { failed: error => notice(qsTr("%1 cannot be installed").arg(gameTitle(gameId)), error) })
    }
    // A port to play the game with, built on its files; Play uses it from then on.
    function installPort(gameId, slug) {
        const name = installName(gameId), id = beginInstall(gameId)
        if (!id) return
        Busy.say(name, id, qsTr("Starting the download…"))
        Busy.call(name, id, "ports.installFor", { gameId: gameId, slug: slug },
                  () => toast(qsTr("Added to downloads"), "info", gameImage(gameId), "install-start"),
                  { failed: error => notice(qsTr("%1 cannot be installed").arg(gameTitle(gameId)), error) })
    }
    function resumeGame() {
        if (!runningId) return
        overlayPowerOpen = false
        overlayKeyboardOpen = false
        overlayGameLink = null
        closeGuide(false)
        Gamepad.target = null
        Gamescope.showGame()
        const id = runningId
        Backend.call("library.setFrozen", { frozen: false }, () => {
            if (runningId === id && !guideOpen && !overlayPowerOpen && !overlayKeyboardOpen && !overlayGameLink && !quitting)
                Gamescope.showGame()
        })
        if (managedLauncherRunning && running.pointer) applyGamepadProfile(running.gamepadProfile)
        Gamepad.passthrough = true
    }
    // The emulator's own menu, in the game: back to it, then the buttons that open it.
    function openEmulatorMenu() {
        resumeGame()
        emulatorMenuTimer.restart()
    }
    Timer {
        id: emulatorMenuTimer
        interval: 500       // the game goes on again first
        onTriggered: {
            const buttons = home.running && home.running.emulatorMenu || []
            if (!buttons.length || !Gamepad.passthrough) return
            if (Gamepad.mouseMode || !Gamepad.tapGame(buttons))
                home.toast(qsTr("Press %1 together to open the emulator's menu.").arg(buttons.map(b => Buttons.padLabel(b)).join(" + ")), "info")
        }
    }
    function openOverlayKeyboard() {
        if (!runningId || overlayKeyboardOpen) return
        if (overlayGameLink) {
            if (overlayLinkLoader.item && typeof overlayLinkLoader.item.toggleKeyboard === "function")
                overlayLinkLoader.item.toggleKeyboard()
            return
        }
        guideOpen = false
        guideMenu.subPanel = ""
        overlayPowerOpen = false
        Backend.call("library.setFrozen", { frozen: false })
        Gamescope.showGame()
        overlayKeyboardOpen = true
        Gamepad.target = overlay
        Gamepad.passthrough = false
        Qt.callLater(() => {
            if (overlayKeyboardLoader.item) overlayKeyboardLoader.item.forceActiveFocus()
        })
    }
    function closeOverlayKeyboard() {
        if (!overlayKeyboardOpen) return
        overlayKeyboardOpen = false
        Gamepad.target = null
        Gamescope.showGame()
        if (managedLauncherRunning && running.pointer) applyGamepadProfile(running.gamepadProfile)
        Gamepad.passthrough = true
    }
    function goHome() {
        // Never expose the full Home UI while a game is running — only quick overlays.
        if (runningId) { openGuide(); return }
        closeGuide(true)
    }
    // The running game opened a web page: show it inside the overlay over the
    // game (never dropping to full Home); B goes right back to the game.
    function showGameLink(params) {
        if (!runningId) {
            closeHomeQuick()
            Gamepad.target = home
            Gamepad.passthrough = false
            if (stack.currentItem && stack.currentItem.objectName === "consoleWebPage")
                stack.currentItem.url = params.url
            else push(Qt.resolvedUrl("GameLinkPage.qml"), { shell: home, url: params.url })
            return
        }
        // OAuth redirects can call a listener in the running launcher. Thaw it
        // even when the link arrived while the Guide had frozen the session.
        Backend.call("library.setFrozen", { frozen: false })
        if (Gamescope.available) {
            guideOpen = false
            guideMenu.subPanel = ""
            overlayPowerOpen = false
            overlayKeyboardOpen = false
            overlayGameLink = { url: params.url, title: params.title }
            Gamepad.target = overlay
            Gamepad.passthrough = false
            Qt.callLater(() => { if (overlayLinkLoader.item) overlayLinkLoader.item.forceActiveFocus() })
            return
        }
        closeGuide(true)
        Gamepad.target = home
        Gamepad.passthrough = false
        push(Qt.resolvedUrl("GameLinkPage.qml"), { shell: home, url: params.url, gameTitle: params.title })
    }
    // The web browser: over the game while one runs (which stays as the Guide
    // left it, paused or not), else a page of its own.
    property string browserUrl: ""      // where it was, when a game was gone back to
    function openBrowser(query) {
        const first = { shell: home, query: query || "" }
        if (runningId && Gamescope.available) {
            guideOpen = false
            guideMenu.subPanel = ""
            overlayPowerOpen = false
            overlayKeyboardOpen = false
            overlayGameLink = { browser: true }
            Gamepad.target = overlay
            Gamepad.passthrough = false
            Qt.callLater(() => { if (overlayLinkLoader.item) overlayLinkLoader.item.forceActiveFocus() })
            return
        }
        if (runningId) closeGuide(true)
        closeHomeQuick()
        Gamepad.target = home
        Gamepad.passthrough = false
        push(Qt.resolvedUrl("BrowserPage.qml"), first)
    }
    function closeGameLink() {
        overlayGameLink = null
        resumeGame()
    }
    // Frame generation in the guide (B21), for every theme: its multiplier
    // while it runs; otherwise Off, and A turns it on for this game and
    // starts the game again (it is set up at launch, never mid-game).
    function frameGenActive(fg) { return !!(fg && fg.running && fg.running.active) }
    function frameGenText(fg) {
        return qsTr("Post-processing") + ": " + (Busy.on("framegen") ? Busy.text("framegen") : frameGenActive(fg) ? fg.running.settings.multiplier + "\u00d7" : qsTr("Off"))
    }
    function frameGenHint(fg) {
        if (frameGenActive(fg)) return qsTr("A changes it")
        return fg && fg.reason ? fg.reason : qsTr("Requires game restart")
    }
    function restartWithFrameGen(fg) {
        if (fg && fg.reason) { toast(fg.reason, "bad"); return }
        const id = runningId
        quitting = true
        overlayPowerOpen = false
        closeGuide(false)
        Gamepad.target = overlay
        Gamepad.passthrough = false
        toast(qsTr("Restarting %1 with post-processing").arg(runningGame && runningGame.title ? runningGame.title : qsTr("the game")))
        Backend.call("framegen.turnOnAndRestart", {}, (r, err) => {
            if (err) { quitting = false; toast(err, "bad"); if (runningId === id) resumeGame() }
        })
    }
    function restartGame() {
        const id = runningId
        quitting = true
        overlayGameLink = null
        closeGuide(false)
        Gamepad.target = overlay
        Gamepad.passthrough = false
        Backend.call("library.restart", { gameId: id }, (r, err) => {
            if (err) {
                quitting = false
                toast(err, "bad")
                if (runningId === id) resumeGame()
            }
        })
    }
    // From Home: asked first, as the Guide does (GuideMenu).
    function askQuitGame() {
        quitConfirm.returnFocus = home.activeFocusItem
        quitConfirm.ask(qsTr("Quit %1?").arg(runningGame.title || qsTr("the game")), qsTr("Anything you have not saved in the game is lost."),
                        qsTr("Quit game"), () => home.quitGame())
    }
    function quitGame() {
        const id = runningId
        quitting = true
        overlayPowerOpen = false
        overlayKeyboardOpen = false
        overlayGameLink = null
        closeGuide(false)
        // The shell keeps the controller while the game closes: nothing is
        // passed on, and the cover is in front.
        Gamepad.target = overlay
        Gamepad.passthrough = false
        Backend.call("library.quit", {}, (r, err) => {
            // Refused: the game goes on, and has the controller back.
            if (err) { launchNext = ""; quitting = false; toast(err, "bad"); if (runningId === id) resumeGame() }
        })
    }
    // Guide at Home (no game running): Quick Settings over Home, nothing about
    // a game. Guide again, or B, closes it.
    property bool quickOpen: false
    onQuickOpenChanged: Sounds.play(quickOpen ? "quick-open" : "quick-close")
    // Where focus was, and its parents: the row itself may be rebuilt while
    // the panel is open (a list refreshing its data), its list will not be.
    property var quickReturn: []
    function openHomeQuick() {
        if (quickOpen || updateScreen.visible) return
        if (Theme.panes) { if (!stack.find(p => p && p.busyScreen)) openArea("settings"); return }   // all of it is there
        // A keyboard left open would keep every button (P2-29).
        homeKeyboardOpen = false
        Gamepad.closeKeyboards()
        const chain = []
        for (let it = home.activeFocusItem; it; it = it.parent) chain.push(it)
        quickReturn = chain
        quickOpen = true
        homeQuick.reset()
        homeQuick.forceActiveFocus()
    }
    function closeHomeQuick() {
        if (!quickOpen) return
        quickOpen = false
        const chain = quickReturn
        quickReturn = []
        // Only what was under it: past the page stack (or the overlay that
        // had focus, gone by now) the chain reaches the full-window item that
        // holds them all, and focus resting there took no D-pad input at all.
        for (const it of chain) {
            try {
                if (!it || it === stack || it === home.contentItem || stack.parent === it) break
                if (!it.visible) continue
                it.forceActiveFocus()
                if (home.activeFocusItem && home.activeFocusItem !== home.contentItem) return
            } catch (e) { /* destroyed while the panel was open */ }
        }
        focusContent()
    }
    function openGuide() {
        if (startCover || updateScreen.visible) return      // starting or updating: nothing opens behind its screen
        if (runningId !== "") {
            refreshEmulatorSettings()
            loadGameControls()
            closeHomeQuick()
            overlayPowerOpen = false
            overlayKeyboardOpen = false
            Gamescope.gameInFront = true
            Backend.call("library.setFrozen", { frozen: true })
            guideOpen = true
            guideMenu.reset()
            Gamepad.target = overlay
            Gamepad.passthrough = false
            guideMenu.forceActiveFocus()
        } else {
            openHomeQuick()
        }
    }
    function closeGuide(stayHome) {
        if (!guideOpen) return
        guideOpen = false
        guideMenu.subPanel = ""
        // Keep Qt focus off Home while the gamescope base layer is a session.
        Gamepad.target = stayHome ? home : null
        if (stayHome) Qt.callLater(() => { if (!runningId) Gamepad.focusTarget() })
        // Never pass the pad through under the on-screen keyboard: its keys
        // would reach the launcher behind it as clicks (Battle.net sign-in).
        Gamepad.passthrough = !stayHome && Gamescope.gameInFront && !overlayKeyboardOpen
    }
    // Closed again, it goes back to what it was opened over: the game, the
    // Guide, or the console's own screens with the game stopped behind them.
    property bool powerOverGuide: false
    function openOverlayPowerMenu() {
        if (!runningId || !guideOpen && !Gamescope.gameInFront) { closeHomeQuick(); powerMenu.open(); return }
        powerOverGuide = guideOpen
        guideOpen = false
        overlayKeyboardOpen = false
        Backend.call("library.setFrozen", { frozen: true })
        overlayPowerOpen = true
        Gamepad.target = overlay
        Gamepad.passthrough = false
        overlayPowerMenu.open()
    }
    function closeOverlayPowerMenu() {
        if (!overlayPowerOpen) return
        overlayPowerOpen = false
        if (quitting || isStopping) {
            // Still closing: the shell keeps the controller behind the cover
            // (B18); resuming would drive the closing game blind (P2-24).
            Gamepad.target = overlay
            Gamepad.passthrough = false
            return
        }
        if (powerOverGuide && runningId) { guideOpen = true; guideMenu.forceActiveFocus(); return }
        resumeGame()
    }

    // A launch can announce its final Controls profile after the session ID.
    // Only apply changes from the daemon, so freeze/thaw updates preserve a
    // player's manual choice of Controls for this session.
    property string announcedProfileId: ""
    property bool announcedPointer: false
    property var profileBeforePointer: null
    onRunningChanged: {
        Gamescope.quietWindows = running && running.quiet ? running.quiet : []
        const prof = running && running.gamepadProfile
        const id = prof ? prof.id : ""
        const isPointer = !!(running && running.pointer)
        if (runningId && isPointer && !announcedPointer) {
            profileBeforePointer = activeGamepadProfile
        }
        const leavingPointer = runningId && !isPointer && announcedPointer
        announcedPointer = runningId ? isPointer : false
        if (leavingPointer) {
            const restore = profileBeforePointer
            profileBeforePointer = null
            announcedProfileId = id
            applyGamepadProfile(restore || prof || gamepadProfiles[0])
            return
        }
        if (id !== announcedProfileId) {
            announcedProfileId = id
            if (runningId) applyGamepadProfile(prof || gamepadProfiles[0])
        }
    }

    onRunningIdChanged: {
        gameControls = null
        loadGameControls()
        profileBeforePointer = null
        announcedPointer = !!(running && running.pointer)
        emulatorRows = []
        refreshEmulatorSettings()
        loadRunningAchievements()
        hasShownGame = false
        overlayPowerOpen = false
        overlayKeyboardOpen = false
        overlayGameLink = null
        // The Home keyboard never comes back by itself after a game (P2-29).
        homeKeyboardOpen = false
        Gamescope.game = runningId
        if (runningId) {
            wake()
            Gamescope.gameInFront = true
            Gamepad.target = launchCover ? home : null
            Gamepad.passthrough = !launchCover
            const prof = (running && running.gamepadProfile) ? running.gamepadProfile : gamepadProfiles[0]
            announcedProfileId = running.gamepadProfile ? prof.id : ""
            applyGamepadProfile(prof)
            startCover = false      // launchCover has it from here
            if (launchCover) startShield.forceActiveFocus()
            if (running.pointer)
                toast(qsTr("Left stick moves the pointer, A clicks, Guide + X opens keyboard."))
            else if (prof.mode === "kbm")
                toast(qsTr("Input type: %1").arg(inputTypeName(prof.mode)), "info")
        } else {
            startCover = false
            if (yieldedToGame) restoreDesktop()
            closeGuide(true)
            quitting = false
            if (launchNext) {
                const next = launchNext
                launchNext = ""
                switchPatience.stop()
                Qt.callLater(() => home.launch(next))
            }
            Gamepad.target = home   // back from the closing cover (B18)
            announcedProfileId = ""
            applyGamepadProfile(gamepadProfiles[0])
            Gamepad.passthrough = false
            Qt.callLater(focusContent)
        }
    }

    // First start: the onboarding page, once the console service answers.
    property bool onboardingChecked: false
    property bool settingUp: false      // OnboardingPage is on, or a page over it
    Timer { id: onboardingAgain; interval: 2000; onTriggered: home.checkOnboarding() }
    function checkOnboarding() {
        if (onboardingChecked || !Backend.connected || !bootSplash.done) return
        onboardingChecked = true
        if (desktopSession || Ui.desktopMode || Backend.previewValue("MUDOS_DESKTOP_MODE")) { Ui.desktopMode = true; return }
        Backend.call("system.onboarding", {}, (r, err) => {
            // No answer: ask again, or a new console is never set up.
            if (err || !r) { home.onboardingChecked = false; onboardingAgain.restart(); return }
            if (!r.done) push(Qt.resolvedUrl("OnboardingPage.qml"), { shell: home })
            // Restarted part-way through the first library build: back to it.
            else if (!r.libraryBuilt) push(Qt.resolvedUrl("LibrarySetupPage.qml"), { shell: home })
        })
    }
    Connections {
        target: Backend
        function onConnectedChanged() {
            home.checkOnboarding()
            if (Backend.connected) {
                home.loadSocial()
                home.loadIdle()
                // Signed out of a store while the shell was not there to hear of it.
                Backend.call("web.status", {}, (r, e) => { if (!e && r && r.forget.length) Web.forget(r.forget) })
                home.loadDisplay()
                home.loadPerfOverlay()
                home.loadGamepadProfiles()
                Backend.call("network.status", {}, (r, e) => { if (!e && r) Ui.network = r })
                Backend.call("remote.status", {}, (r, e) => { if (!e) remoteKeys.pending = r.pending || [] })
                Backend.call("session.info", {}, (r, err) => {
                    if (!err && r) {
                        if (r.mode === "desktop") Ui.desktopMode = true
                        home.modeKnown = true
                    }
                })
                Backend.call("system.info", {}, (r, err) => {
                    if (!err && r) {
                        if (r.canSuspend !== undefined) home.canSuspend = !!r.canSuspend
                        if (r.canHibernate !== undefined) home.canHibernate = !!r.canHibernate
                        if (r.profile) {
                            Ui.hardwareProfile = r.profile
                            if (r.profile === "handheld") Ui.touchMode = true
                        }
                        home.loadHandheldStatus()
                    }
                })
            }
        }
    }
    function loadHandheldStatus() {
        Backend.call("handheld.status", {}, (r, err) => {
            if (!err && r) Ui.handheldStatus = r
        })
    }
    Timer {
        interval: 10000   // the charger shows soon after it is plugged in
        running: Backend.connected && (Ui.hardwareProfile === "handheld" || (Ui.handheldStatus && Ui.handheldStatus.battery && Ui.handheldStatus.battery.present))
        repeat: true
        onTriggered: home.loadHandheldStatus()
    }
    // The handheld's own battery running low: once at each level (BatteryAlerts),
    // over the game too. Held back while nobody could see it: behind the boot
    // splash, or with the display off; it is then said on waking.
    BatteryAlerts { id: batteryAlerts }
    function checkBattery() {
        if (!bootSplash.done || idleStage === 2) return
        const battery = Ui.handheldStatus && Ui.handheldStatus.battery
        const level = batteryAlerts.take(battery)
        if (!level) return
        const left = qsTr("%1%").arg(Format.number(battery.percent))
        if (level === 20) toast(qsTr("Battery at %1").arg(left), "info", "", "", 6000)
        else if (level === 10) toast(qsTr("Battery low: %1 left. Plug in soon.").arg(left), "warn", "", "controller-low", 9000)
        else toast(qsTr("Battery almost empty: %1 left. Save your game and plug in now.").arg(left), "bad", "", "", 15000)
    }
    onIdleStageChanged: checkBattery()
    Connections {
        target: Ui
        function onHandheldStatusChanged() { home.checkBattery() }
    }

    property var homePage: null
    Component { id: homeComponent; HomePage { shell: home; place: Qt.rect(-stack.x, 0, stage.width, stage.height) } }
    function buildHome() {
        homePage = stack.replace(null, homeComponent, {}, StackView.Immediate)
        bootSplash.homeReady = true
        if (Backend.previewValue("TAB") || Backend.previewValue("OPEN") || Backend.previewValue("SEQ")) previewOpen.start()
    }
    // Ambient motion pauses while the screen is dimmed/blanked (idleStage > 0)
    // or a game is in front (Gamescope.gameInFront), so waves stay animated the
    // whole time you are using or viewing the console menus with zero impact on
    // game performance. Any input wakes it (main.cpp emits Gamepad.anyInput).
    function wake() {
        // Back from idle: a small swell runs through the waves as they pick up.
        if (!Ui.ambient) Motion.cue("stir", { sound: false })
        Ui.ambient = true
        idleSince = Date.now()
        idleSleepAsked = false
        if (idleStage > 0) setIdleStage(0)
    }
    // ---- Idle: the display dims, turns off, then the console sleeps --------
    // Timeouts from System › Display & sleep (system.idleSettings, minutes,
    // 0 never). Counted from the last input of any kind, a game's included
    // (the input engine passes every pad's buttons to the shell). Sleep is
    // the daemon's to decide (system.idleSleep: never during a game or a
    // download).
    property var idle: ({ dimMinutes: 5, offMinutes: 15, sleepMinutes: 30 })
    property var display: ({ refreshHz: 0 })
    property int idleStage: 0            // 0 awake, 1 dimmed, 2 display off
    property real idleSince: Date.now()
    property real idleTicked: Date.now()
    property bool idleSleepAsked: false
    property int idleBrightness: -1      // the backlight before dimming (handhelds)
    function loadIdle() { Backend.call("system.idleSettings", {}, (r, e) => { if (!e && r) home.idle = r }) }
    function applyDisplay(d) {
        if (Gamescope.available && d && d.refreshHz !== undefined)
            Gamescope.setRefreshRate(d.refreshHz)
    }
    // System › Display and sleep, and the Quick settings tile.
    function setRefreshRate(hz, done) {
        Busy.run("display", qsTr("Changing…"), "system.setDisplaySettings", { refreshHz: hz }, r => {
            if (!r) return
            home.display = r
            home.applyDisplay(r)
            if (done) done(r)
        }, { about: "refreshHz" })
    }
    function refreshLabel(hz) {
        if (hz > 0) return qsTr("%1 Hz").arg(Format.number(hz))
        return Gamescope.refreshRate > 0 ? qsTr("Auto (%1 Hz)").arg(Format.number(Gamescope.refreshRate)) : qsTr("Auto")
    }
    function loadDisplay() {
        Backend.call("system.displaySettings", {}, (r, e) => {
            if (!e && r) { home.display = r; home.applyDisplay(r) }
        })
    }
    function setIdleStage(stage) {
        const was = idleStage
        idleStage = stage
        Ui.ambient = stage === 0
        Gamepad.blanked = stage === 2
        if (stage > 0 && was === 0) {
            Backend.call("handheld.status", {}, (r, e) => {
                if (e || !r || !r.brightness || !r.brightness.available || home.idleStage === 0) return
                home.idleBrightness = r.brightness.percent
                home.idleBacklight()
            })
        } else {
            idleBacklight()
        }
    }
    function idleBacklight() {
        if (idleBrightness < 0) return
        const level = idleStage === 0 ? idleBrightness : idleStage === 1 ? Math.max(5, Math.round(idleBrightness * 0.3)) : 5
        Backend.call("handheld.setBrightness", { percent: level }, () => {})
        if (idleStage === 0) idleBrightness = -1
    }
    Timer {
        interval: 5000
        repeat: true
        running: Backend.connected
        onTriggered: {
            const now = Date.now()
            // Just woken from sleep (the clock jumped): awake, from now.
            if (now - home.idleTicked > 60000) { home.idleTicked = now; home.wake(); return }
            home.idleTicked = now
            const minutes = (now - home.idleSince) / 60000
            const i = home.idle
            const want = i.offMinutes && minutes >= i.offMinutes ? 2 : i.dimMinutes && minutes >= i.dimMinutes ? 1 : 0
            if (want > home.idleStage) home.setIdleStage(want)
            if (i.sleepMinutes && minutes >= i.sleepMinutes && !home.idleSleepAsked) {
                home.idleSleepAsked = true   // asked once per idle spell
                Backend.call("system.idleSleep", {}, (r, e) => {
                    if (!e && r && !r.slept) console.info("idle: not sleeping:", r.reason)
                })
            }
        }
    }
    Connections {
        target: Gamepad
        function onAnyInput() { home.wake(); Motion.settle() }
    }
    // Focus never stays in a page below the top of the stack. A page's
    // delayed focus call (Qt.callLater, a Behavior) can land after another
    // page was pushed over it; the controller then drives the hidden page and
    // B cannot back out (found by the UI fuzzer: aqua's dock under Game
    // Detail). Overlays and dialogs outside the stack are left alone.
    onActiveFocusItemChanged: Qt.callLater(keepFocusOnTop)
    function keepFocusOnTop() {
        if (canCancelLaunch && !guideOpen && !topModal(home)) {
            if (!startShield.activeFocus) startShield.forceActiveFocus()
            return
        }
        // The full-window item holding the pages and overlays takes no input:
        // focus left there (an overlay closed under it) goes to the page.
        if (home.activeFocusItem === stage || home.activeFocusItem === home.contentItem) {
            console.info("focus: back to the page from the window")
            focusContent()
            return
        }
        // Nor behind Quick settings or the install questions: a pad that
        // dropped out and came back, or a notice closed over them, left them
        // on screen for good with the controller on the page behind.
        const over = updateScreen.visible ? updateScreen
                   : runningId || homeKeyboardOpen || topModal(home) || noController.visible || bootSplash.showRecovery ? null
                   : installChoice.visible ? installChoice : quickOpen ? homeQuick : null
        if (over) {
            for (let it = home.activeFocusItem; it; it = it.parent) if (it === over) return
            console.info("focus: moved back to what is open over the page")
            over.forceActiveFocus()
            return
        }
        if (stack.depth < 2 || !stack.currentItem) return
        const below = []
        for (let i = 0; i < stack.depth - 1; i++) below.push(stack.get(i, StackView.DontLoad))
        for (let it = home.activeFocusItem; it; it = it.parent) {
            if (it === stack.currentItem) return
            if (below.indexOf(it) >= 0) {
                console.info("focus: moved back from a page under the top one")
                stack.currentItem.forceActiveFocus()
                return
            }
        }
    }

    // UI test probe (Backend.probeEnabled: MUDOS_STATE_PROBE set): the
    // navigation state as JSON whenever it changes, for the chaos fuzzer.
    function describeItem(item) {
        if (!item) return ""
        const parts = []
        for (let it = item; it && parts.length < 5; it = it.parent) {
            const t = String(it).split("(")[0].replace(/_QML(TYPE)?_\d+$/, "")
            parts.push(it.objectName ? t + "#" + it.objectName : t)
        }
        return parts.join(" < ")
    }
    // Where the selection is, beyond the focused item: themes whose menus keep
    // focus on one scope and move a highlight (XMB, teletext, the
    // aqua dock) change only these.
    function selectionSignature(root) {
        const out = []
        let budget = 600
        const walk = (it) => {
            if (!it || budget-- <= 0 || !it.visible) return
            for (const k of ["currentIndex", "selected", "page", "sel", "sub", "target", "chosen", "section", "cat"]) {
                const v = it[k]
                if (typeof v === "number") out.push(k + v)
            }
            if (it.busy === true) out.push("busy")
            if (typeof it.contentX === "number" && typeof it.contentY === "number")
                out.push("s" + Math.round(it.contentX) + "," + Math.round(it.contentY))
            for (const c of it.children || []) walk(c)
        }
        walk(root)
        return out.join(" ")
    }
    Timer {
        interval: 200
        repeat: true
        running: Backend.probeEnabled()
        property string last: ""
        onTriggered: {
            const f = home.activeFocusItem
            const state = {
                depth: stack.depth,
                page: home.describeItem(stack.currentItem).split(" < ")[0],
                pagesOpen: Ui.pagesOpen,
                sheetsOpen: Ui.sheetsOpen,
                guideOpen: home.guideOpen || home.quickOpen,
                powerMenu: powerMenu.visible,
                pairing: pairing.visible,
                notice: notices.visible,
                installChoice: installChoice.visible,
                noController: noController.active,
                theme: Themes.current,
                layout: Theme.layout,
                ambient: Ui.ambient,
                focus: home.describeItem(f),
                focusRect: f ? (function() { const p = f.mapToItem(null, 0, 0)
                                  return [Math.round(p.x), Math.round(p.y), Math.round(f.width), Math.round(f.height)].join(",") })() : "",
                selection: home.selectionSignature(stack.currentItem),
                focusVisible: !!f && f.visible && (f.width > 0 && f.height > 0 || f.children.length > 0),
                focusInWindow: !!f && f !== home.contentItem
            }
            const json = JSON.stringify(state)
            if (json === last) return
            last = json
            Backend.probe(JSON.stringify(Object.assign({ t: Date.now() }, state)))
        }
    }

    // Preview shell only: a tab or page to show at start, or a sequence of
    // them (MUDOS_PREVIEW_SEQ: [{tab, open, props}], one every 5 s, each step
    // logged), for screenshots of every view.
    property var previewSteps: []
    property int previewStep: -1
    Timer {
        id: previewOpen
        interval: 3500
        repeat: true
        onTriggered: {
            if (home.previewStep < 0) {
                const seq = Backend.previewValue("SEQ")
                home.previewSteps = seq ? JSON.parse(seq)
                    : [{ tab: Backend.previewValue("TAB"), open: Backend.previewValue("OPEN"),
                         props: JSON.parse(Backend.previewValue("PROPS") || "{}") }]
                interval = parseInt(Backend.previewValue("STEP_MS")) || 5000
            }
            home.previewStep++
            home.requestActivate()   // offscreen: focus (selections) needs an active window
            const step = home.previewSteps[home.previewStep]
            if (!step) { stop(); console.info("preview: done"); return }
            stack.pop(null, StackView.Immediate)
            guidePreview.active = false
            if (powerMenu.visible) powerMenu.close()
            if (step.tab !== undefined && step.tab !== "") home.showTab(parseInt(step.tab))
            if (step.settings !== undefined) home.openSettings(step.settings, step.row || "")
            if (step.area) home.openArea(step.area)
            if (step.open) home.lay(Qt.resolvedUrl(step.open),
                                      Object.assign(step.shell === false ? {} : { shell: home }, step.props || {}),
                                      StackView.Immediate)
            if (step.guide) {
                guidePreview.active = true
                if (guidePreview.item) guidePreview.item.reset()
                if (typeof step.guide === "string" && guidePreview.item)
                    guidePreview.item.openSubPanel(step.guide)
            }
            if (step.power) powerMenu.open()
            if (step.toast) home.toast(step.toast, "good")
            // One of the questions over every page: { dialog: "pairing", args: [...] }
            if (step.dialog) {
                const d = { pairing: pairing, notice: notices, remoteKey: remoteKeys, quit: quitConfirm }[step.dialog]
                Qt.callLater(() => (d.ask || d.show || d.open)(...(step.args || [])))
            }
            // A function of the page or something in it (its search keyboard, its options)
            if (step.call) Qt.callLater(() => {
                const find = (item) => {
                    if (!item) return null
                    if (typeof item[step.call] === "function") return item
                    for (const child of item.children || []) { const hit = find(child); if (hit) return hit }
                    return null
                }
                const target = find(stack.currentItem)
                if (!target) console.warn("preview: no", step.call)
                else if (step.focus) target.forceActiveFocus()   // focus what has it: its selection shows
                else target[step.call](...(step.args || []))
            })
            // Presses, one every 300 ms: ["Down", "Right", ...] (to see a page as it is navigated)
            if (step.keys) {
                const names = { Up: Qt.Key_Up, Down: Qt.Key_Down, Left: Qt.Key_Left, Right: Qt.Key_Right,
                                A: Qt.Key_Return, B: Qt.Key_Escape, X: Buttons.x, Y: Buttons.y,
                                LT: Buttons.lt, RT: Buttons.rt, LB: Buttons.lb, RB: Buttons.rb,
                                Start: Buttons.start, Select: Buttons.select }
                step.keys.forEach((k, i) => previewKeys.createObject(home, { key: names[k] || k, interval: 600 + 300 * i }))
            }
            console.info("preview: step", home.previewStep)
            if (Backend.previewValue("SHOTS")) previewShot.restart()
        }
    }
    Component {
        id: previewKeys
        Timer {
            property int key
            running: true
            onTriggered: { Gamepad.tap(key); destroy() }
        }
    }
    // MUDOS_PREVIEW_SHOTS=<folder>: the window saves its own picture of each
    // step there (NN-name.png), so screenshots need no X server or grabber
    // (QT_QPA_PLATFORM=offscreen works).
    Timer {
        id: previewShot
        interval: Math.max(400, previewOpen.interval - 600)
        onTriggered: {
            const n = home.previewStep, step = home.previewSteps[n] || {}
            const name = String(n).padStart(2, "0") + "-" + String(step.name || "step").replace(/ /g, "-")
            home.contentItem.grabToImage(result => {
                result.saveToFile(Backend.previewValue("SHOTS") + "/" + name + ".png")
                console.info("preview: shot", name)
            })
        }
    }
    property bool built: false
    onFrameSwapped: if (!built) {
        built = true
        console.info("boot: first frame")   // the splash, continuing Plymouth's
        Qt.callLater(buildHome)
        Qt.callLater(Sounds.begin)
    }

    Component.onCompleted: {
        if (desktopSession) {
            Ui.desktopMode = true
            modeKnown = true
        }
        Gamescope.registerHome(home)
        Gamepad.target = home
        Qt.callLater(Gamepad.focusTarget)   // once the window is actually shown
        if (bootSplash.showRecovery) recovery.forceActiveFocus()
        else bootSplash.forceActiveFocus()
    }

    Connections {
        target: Gamepad
        function onVolumeKey(key, down) {
            if (down) home.wake()   // a volume press is input too: it wakes the display
            home.volumeKey(key, down)
        }
        function onEngineMenu(menu) { gameLayoutMenu.update(menu) }
        function onGuidePressed() {
            // What decides what Guide does, for the journal (_COMM=mudos-shell).
            console.info("guide: running", home.runningId || "-", "inFront", Gamescope.gameInFront,
                         "shown", Gamescope.gameShown, "guideOpen", home.guideOpen,
                         "overlay", Gamescope.available, "powerMenu", powerMenu.visible, "overlayPower", home.overlayPowerOpen)
            if (home.overlayPowerOpen) home.closeOverlayPowerMenu()
            if (updateScreen.visible) return
            // The game is closing behind its cover: Guide must not hand the
            // controller back to it (resumeGame passes input through: P2-24).
            else if (home.runningId !== "" && (home.quitting || home.isStopping)) return
            else if (powerMenu.visible) powerMenu.close()
            else if (home.overlayGameLink) home.closeGameLink()
            else if (home.overlayKeyboardOpen) home.closeOverlayKeyboard()
            else if (home.guideOpen) home.resumeGame()
            else if (home.quickOpen) home.closeHomeQuick()
            else home.openGuide()
        }
        function onGuideKeyboardRequested() {
            if (home.runningId !== "" && (home.quitting || home.isStopping)) return
            if (home.overlayGameLink) {
                if (overlayLinkLoader.item && typeof overlayLinkLoader.item.toggleKeyboard === "function")
                    overlayLinkLoader.item.toggleKeyboard()
            } else if (home.runningId !== "") {
                if (home.overlayKeyboardOpen) home.closeOverlayKeyboard()
                else home.openOverlayKeyboard()
            } else if (topModal(home) || remoteKeys.visible || installChoice.visible || home.quickOpen) {
                return      // what is in front has the controller: no keyboard for the page behind
            } else if (stack.currentItem && typeof stack.currentItem.toggleKeyboard === "function") {
                stack.currentItem.toggleKeyboard()
            } else {
                if (!home.homeKeyboardOpen) home.homeKbTarget = home.activeFocusItem
                home.homeKeyboardOpen = !home.homeKeyboardOpen
                if (home.homeKeyboardOpen)
                    Qt.callLater(() => { if (homeKeyboardLoader.item) homeKeyboardLoader.item.forceActiveFocus() })
            }
        }
        function onGuideHeld() {
            // Over an in-game web page (a sign-in): the power menu would open
            // beneath it, and closing it would drop the page (P2-23).
            if (home.overlayGameLink) return
            if (home.runningId !== "") {
                if (!home.overlayPowerOpen) home.openOverlayPowerMenu()
            } else if (!home.guideOpen) {
                home.closeHomeQuick()
                powerMenu.open()
            }
        }
    }
    Connections {
        target: Backend
        function onError(message) { home.toast(message, "bad") }
        function onNotification(method, params) {
            if (method === "social.changed") home.social = params
            else if (method === "web.forget") Web.forget(params.sites)
            else if (method === "network.changed") Ui.network = params
            else if (method === "perfoverlay.changed") home.perfOverlay = params
            else if (method === "gamepad.changed" && params && params.profiles) home.gamepadProfiles = params.profiles
            else if (method === "social.toast") home.socialToast(params)
            else if (method === "gameSettings.syncFailed")
                home.toast(qsTr("%1: game settings kept on this console").arg(params.title), "warn")
            else if (method === "gameSettings.deferred" && params.gameId === home.runningId)
                home.toast("Some settings will apply after a restart", "warn")
            else if (method === "achievements.unlocked")
                home.socialToast({ kind: "achievement", icon: params.icon, text: qsTr("Achievement unlocked: %1").arg(params.name) })
            else if (method === "achievements.changed" && params && params.gameId === home.runningId)
                home.runningAchievements = Object.assign({}, home.runningAchievements || {}, params)
            if (method === "notice") home.notice(params.title || "", params.text || "")
            // A launcher's sign-in form is ready for typing (Ubisoft Connect).
            if (method === "launcher.keyboard" && params && params.gameId === home.runningId
                && home.clientSignInRunning && !home.guideOpen && !home.overlayPowerOpen
                && !home.overlayGameLink && !home.overlayKeyboardOpen)
                home.openOverlayKeyboard()
            if (method === "saves.conflict" && params.starting) home.chooseSaves(params)
            else if (method === "saves.conflict")
                home.notice(params.title + ": saves changed in two places",
                            params.message + " Nothing was overwritten. Choose which to keep on the game's page, under Cloud saves.")
            if (method === "game.failed") {
                let title = params.title || home.gameTitle(params.gameId)
                home.notice(params.stage === "play" ? qsTr("%1 stopped unexpectedly").arg(title)
                                                   : qsTr("%1 did not start").arg(title), params.error)
            }
            // A device asks to stream: ask for its PIN (on the home screen; not over a game).
            if (method === "system.idleChanged" && params) {
                home.idle = params
                if (!params.offMinutes && home.idleStage === 2) home.setIdleStage(params.dimMinutes ? 1 : 0)
                if (!params.dimMinutes && !params.offMinutes && home.idleStage > 0) home.setIdleStage(0)
            }
            if (method === "system.displayChanged" && params) {
                home.display = params
                home.applyDisplay(params)
            }
            if (method === "remote.keyRequest") {
                remoteKeys.pending = remoteKeys.pending.filter(r => r.id !== params.id).concat([params])
                if (home.runningId) {
                    home.toast(params.kind === "adminPassword"
                        ? qsTr("Admin password request waiting for approval")
                        : qsTr("SSH key request waiting for approval"), "warn")
                }
            }
            if (method === "remote.changed") remoteKeys.pending = params.pending || []
            if (method === "remote.keyAdded") home.toast(qsTr("SSH key approved"), "good")
            if (method === "remote.adminPasswordSet") home.toast(qsTr("Admin password updated"), "good")
            if (method === "streaming.pairingRequested" && !home.runningId && !pairing.visible) pairing.open(params)
            if (method === "game.openUrl" && params.gameId === home.runningId) home.showGameLink(params)
            if (method === "job.changed" && params.state === "done" && params.kind === "install") {
                notices.withdraw(params.title + " was not installed")
                home.toast(qsTr("%1 is ready to play").arg(params.title), "good", gameImage(params.gameId), "install-done")
            }
            else if (method === "job.changed" && params.state === "done" && params.kind === "move") {
                notices.withdraw(qsTr("%1 was not moved").arg(params.title))
                home.toast(qsTr("%1 moved to its new drive").arg(params.title), "good", gameImage(params.gameId))
            }
            else if (method === "job.changed" && params.state === "failed") {
                Sounds.play("install-failed")
                home.notice(params.kind === "install" ? params.title + " was not installed"
                            : params.kind === "move" ? qsTr("%1 was not moved").arg(params.title)
                            : params.title + ": something went wrong",
                            params.error)
            }
        }
    }

    // ---- responsive console UI canvas: scales to fill 16:9, 16:10, 21:9, and 4:3 edge-to-edge (#22) ----
    readonly property real uiScale: Math.max(0.25, Math.min(home.width / 1920.0, home.height / 1080.0))
    Item {
        id: stage
        Component.onCompleted: Ui.liquidStage = stage
        width: Math.max(1920, Math.round(home.width / home.uiScale))
        height: Math.max(1080, Math.round(home.height / home.uiScale))
        anchors.centerIn: parent
        scale: home.uiScale
        Keys.onPressed: (event) => {
            if (Nav.sideways(event)) return
            if (!Theme.panes || event.key !== Buttons.lb && event.key !== Buttons.rb) return
            if (!event.isAutoRepeat) home.bumper(event.key === Buttons.lb ? -1 : 1)
            event.accepted = true
        }

        Backdrop { anchors.fill: parent; z: -1 }
        StackView {
            id: stack
            // Blades: the open blade's place, which its pages fill; Home
            // itself reaches past it (HomePage.place).
            property bool whole: false          // the page being opened takes the screen
            property var wholes: []             // and the depths of those that did
            readonly property bool narrow: Theme.layered && !!home.homePage && Ui.openBlade.width > 0 && !whole && !Ui.covered
            x: narrow ? Ui.openBlade.x : 0
            width: narrow ? Ui.openBlade.width : parent.width
            height: parent.height
            focus: true
            onDepthChanged: Ui.pagesOpen = Math.max(0, depth - 1)
            Component.onCompleted: {
                Ui.covered = Qt.binding(() => stack.depth > 1 && stack.wholes.includes(stack.depth))
            }
            // Home is built after the first frame, which is the boot splash:
            // the splash is on screen at once, home is ready behind it.
            initialItem: Item {}
            // Pages change over with a quick fade, never scaled: the glass on
            // them (Liquid) bends what is behind it in place.
            component Fade: NumberAnimation { property: "opacity"; duration: Motion.settleTime; easing.type: Motion.curve }
            // Blades: a page that takes the screen comes once the blades have
            // slid off it (`wait`). One laid on a blade needs no wait, and the
            // blades stay (`staying`). Any page is gone at once.
            property int wait: 0
            property bool staying: false
            property bool replacing: false      // what it opens over is a page on the blade
            pushEnter: Transition {
                SequentialAnimation {
                    PropertyAction { property: "opacity"; value: 0 }
                    PauseAnimation { duration: stack.wait }
                    Fade { from: 0; to: 1 }
                }
            }
            pushExit: Transition {
                SequentialAnimation {
                    PauseAnimation { duration: stack.wait }
                    Fade { from: stack.replacing ? 0 : 1; to: stack.staying ? 1 : 0 }
                }
            }
            popEnter: Transition { Fade { from: Theme.layered ? 1 : 0; to: 1 } }
            popExit: Transition { Fade { from: Theme.layered ? 0 : 1; to: 0 } }
        }

        // Development (no gamescope): F12 shows the Guide here, to see the theme's.
        Image {   // previews: a game's screenshot under the Guide, as on the console
            anchors.fill: parent
            visible: guidePreview.active && source != ""
            source: Backend.previewValue("BACKDROP") ? "file://" + Backend.previewValue("BACKDROP") : ""
            fillMode: Image.PreserveAspectCrop
        }
        Loader {
            id: guidePreview
            anchors.fill: parent
            active: false
            focus: active
            sourceComponent: GuideMenu { shell: home; game: home.runningGame.title ? home.runningGame : ({ title: "A game" }); focus: true }
            onLoaded: item.forceActiveFocus()
        }
        Shortcut {   // development: everything at a fifth of its speed, to judge the motion
            sequence: "F9"
            enabled: !Gamescope.available
            onActivated: Motion.timeScale = Motion.timeScale < 1 ? 1 : 0.2
        }
        Shortcut {   // previewing the first-run pages, likewise
            sequence: "F11"
            enabled: !Gamescope.available
            onActivated: home.push(Qt.resolvedUrl("OnboardingPage.qml"), { shell: home })
        }
        Shortcut {
            sequence: "F12"
            enabled: !Gamescope.available
            onActivated: { guidePreview.active = !guidePreview.active; if (!guidePreview.active) home.focusContent() }
        }

        FocusScope {   // under the start screen, before the game has the controller: presses go nowhere
            id: startShield
            // Only while it is needed: a notice that opened during a start gave
            // the controller back here as it closed, and no press did anything.
            visible: home.startCover || home.launchCover
            Keys.onPressed: (event) => {
                if (!event.isAutoRepeat && (Buttons.is(event, Buttons.b) || event.key === Qt.Key_B)) home.cancelLaunch()
                event.accepted = true
            }
        }
        LaunchScreen {
            anchors.fill: parent
            game: home.coverGame
            mode: home.stopCover ? "stopping" : "starting"
            stage: home.running && home.running.stage ? home.running.stage : ""
            detail: home.running && home.running.detail ? home.running.detail : ""
            HintBar {
                id: cancelHint1
                visible: home.canCancelLaunch
                anchors { right: parent.right; bottom: parent.bottom; rightMargin: rise; bottomMargin: rise }
                hints: [{ button: "b", text: qsTr("Cancel") }]
            }
            // The development Guide (F12, previews) sits under it: without
            // gamescope a game never settles, so the cover would hide it.
            visible: (home.startCover || home.launchCover || home.stopCover) && !guidePreview.active
        }

        QuickSettingsOverlay {
            id: homeQuick
            anchors.fill: parent
            shell: home
            atHome: true
            visible: home.quickOpen
            enabled: visible
            onClosed: home.closeHomeQuick()
        }
        ConfirmDialog { id: quitConfirm; anchors.fill: parent }
        PowerMenu { id: powerMenu; anchors.fill: parent; shell: home }
        PairingDialog { id: pairing; anchors.fill: parent; shell: home }
        NoticeDialog { id: notices; anchors.fill: parent; shell: home }
        OptionsSheet { id: installChoice; anchors.fill: parent; onVisibleChanged: if (!visible) Qt.callLater(home.nextChoice) }
        RemoteKeyDialog {
            id: remoteKeys
            anchors.fill: parent
            shell: home
            readyToShow: Backend.connected && bootSplash.done && !home.runningId && !home.quickOpen
                         && !powerMenu.visible && !pairing.visible && !notices.visible
                         && !installChoice.visible && !updateScreen.visible
        }
        NoControllerOverlay {
            id: noController
            anchors.fill: parent
            shell: home
            active: home.modeKnown && noControllerGraceDone && Gamepad.ready && Gamepad.controllers.length === 0
                    && !Ui.desktopMode
                    && !home.runningId && Backend.connected && !updateScreen.visible && !Backend.previewValue("SEQ")
                    && !Backend.previewValue("TAB") && !Backend.previewValue("OPEN")
        }
        // A BC-250 tuning test, while it runs: its own full screen (F2).
        Bc250TestScreen { anchors.fill: parent; shell: home }
        UpdateScreen { id: updateScreen; anchors.fill: parent; shell: home }
        Toasts { id: toasts; anchors.fill: parent }
        VolumeOsd { id: homeVolumeOsd; anchors.fill: parent; z: 1000 }
        Rectangle {   // idle, where gamescope's notifier window is not there to draw it
            anchors.fill: parent
            z: 1001
            visible: !Gamescope.available
            color: "black"
            opacity: home.idleStage === 2 ? 1 : home.idleStage === 1 && home.idleBrightness < 0 ? 0.6 : 0
            Behavior on opacity { NumberAnimation { duration: home.idleStage ? 1500 : 150 } }
        }

        // Still unreachable after a minute (a crash loop, a broken update):
        // the recovery menu, whose "Restart the console" restarts the
        // services afresh (v1 review P1-4).
        Timer {
            interval: 60000
            running: !Backend.connected && !bootSplash.showRecovery && !updateScreen.visible
            onTriggered: {
                console.warn("boot: console services unreachable for 60 s; showing recovery")
                bootSplash.showRecovery = true
            }
        }
        Rectangle {   // daemon not reachable: say so instead of showing an empty library
            anchors.fill: parent
            visible: !Backend.connected && !updateScreen.visible
            color: Theme.scrim
            Column {
                anchors.centerIn: parent
                spacing: 24
                BusyDots { anchors.horizontalCenter: parent.horizontalCenter }
                Text {
                    anchors.horizontalCenter: parent.horizontalCenter
                    text: "Starting console services…"
                    color: Theme.text
                    font.family: Theme.font
                    font.pixelSize: Theme.textLarge
                }
            }
        }
    }

    function beginUpdate(scope) { updateScreen.begin(scope) }
    function beginUpdateRestart(kind) { updateScreen.beginRestart(kind) }
    function showRecovery() { bootSplash.showRecovery = true }
    function openPowerMenu() {
        if (updateScreen.visible) return
        if (runningId !== "") openOverlayPowerMenu()
        else powerMenu.open()
    }
    function openPairing(request) { pairing.open(request) }

    // Modals (power menu, pairing, notices) each keep the controller while
    // shown, taking focus back when something behind them grabs it. Only
    // the topmost visible one of a window may do that: two reclaiming at
    // once spun the UI and presses landed at random (P2-22). Topmost is the
    // highest z, then the later declared, as they are drawn.
    property var modals: []
    function registerModal(m) { modals = modals.concat([m]) }
    function topModal(win) {
        let top = null, topIndex = -1
        for (let i = 0; i < modals.length; i++) {
            const m = modals[i]
            if (!m || !m.visible || m.Window.window !== win) continue
            if (!top || m.z > top.z || (m.z === top.z && i > topIndex)) { top = m; topIndex = i }
        }
        return top
    }
    function isTopModal(m) { return topModal(m.Window.window) === m }
    // On a modal's close: the one beneath it, if any, takes the controller.
    function focusTopModal(closing) {
        const top = topModal(closing.Window.window)
        if (!top || top === closing) return false
        top.takeFocus()
        return true
    }
    function focusContent() {
        if (stack.currentItem) stack.currentItem.forceActiveFocus()
        else stack.forceActiveFocus()
    }
    function push(component, props) {
        // A game's page fades in (its art comes in on the backdrop,
        // LiquidBackdrop); nothing grows out of its card.
        Motion.cue("enter")
        return lay(component, props || {})
    }
    // Blades: on the open blade, but for what needs the whole screen. The cross: beside it.
    readonly property var pageOnTop: stack.depth > 1 ? stack.currentItem : null
    function lay(component, props, how) {
        const whole = settingUp || !homePage || /(OnboardingPage|LibrarySetupPage|GameLinkPage)\.qml$/.test(String(component))
            || Theme.crossed && /(StorePage|StoreGamePage|StoreCategoryPage|PortsBrowsePage|PortPage|SocialPage|FriendPage)\.qml$/.test(String(component))
        const onBlade = Theme.layered && !whole, fromBlade = Theme.layered && !!homePage && !Ui.covered
        stack.wait = Theme.bladed && fromBlade && whole && !Motion.reduced ? Motion.ms(290) : 0
        stack.staying = onBlade && stack.depth === 1
        stack.replacing = fromBlade && stack.depth > 1
        stack.whole = whole
        stack.wholes = stack.wholes.filter(d => d <= stack.depth).concat(whole ? [stack.depth + 1] : [])
        const page = stack.push(component, props, how === undefined ? StackView.PushTransition : how)
        stack.whole = false
        return page
    }
    function pop(expected) {
        if (stack.depth > 1 && (!expected || stack.currentItem === expected)) {
            Motion.cue("leave")
            stack.pop()
        }
    }

    // Grace timer after boot before showing the "No controller connected" auto-pair overlay
    // (gives USB/BT controllers a couple seconds to enumerate cleanly).
    property bool noControllerGraceDone: false
    Timer {
        id: noControllerGrace
        interval: 2500
        running: bootSplash.done && !noControllerGraceDone
        onTriggered: home.noControllerGraceDone = true
    }
    Connections {
        target: Gamepad
        property int lastCount: Gamepad.controllers.length
        property var lowWarned: ({})
        function onControllersChanged() {
            if (Gamepad.controllers.length > 0) noController.dismissed = false
            const n = Gamepad.controllers.length
            if (n !== lastCount) Sounds.play(n > lastCount ? "controller-on" : "controller-off")
            lastCount = n
            // Once as each controller's battery runs low (again after it charges).
            const low = Object.assign({}, lowWarned)
            for (const c of Gamepad.controllers) {
                const key = c.name + "#" + c.player
                if (!c.wired && c.battery >= 0 && c.battery <= 15) {
                    if (!low[key]) { low[key] = true; Sounds.play("controller-low") }
                } else if (c.battery > 20) delete low[key]
            }
            lowWarned = low
        }
    }

    // ---- starting up: the boot splash, and recovery when it is needed ---------
    BootSplash {
        id: bootSplash
        onFinished: { home.checkOnboarding(); home.focusContent(); home.checkBattery() }
    }
    Loader {
        id: recovery
        anchors.fill: parent
        z: 1001
        active: bootSplash.showRecovery
        focus: active
        sourceComponent: FocusScope {
            focus: true
            RecoveryMenu {
                id: recoveryMenu
                anchors.centerIn: parent
                scale: Math.min(home.width / width, home.height / height)
                focus: true
                onContinued: {   // back to the splash, which finishes starting up
                    bootSplash.showRecovery = false
                    bootSplash.forceActiveFocus()
                    if (bootSplash.ready) bootSplash.finish()
                }
            }
        }
        onLoaded: forceActiveFocus()
    }

    Loader {
        id: homeKeyboardLoader
        active: home.homeKeyboardOpen && !home.runningId
        visible: active
        z: 50
        width: stage.width
        height: stage.height
        anchors.centerIn: parent
        scale: home.uiScale
        sourceComponent: Component {
            FocusScope {
                id: homeKbScope
                focus: true
                OnScreenKeyboard {
                    id: homeKb
                    canFlipDock: true
                    anchors.horizontalCenter: parent.horizontalCenter
                    scale: parent.width > 0 ? Math.min(1, (parent.width - 24) / width) : 1
                    transformOrigin: dockTop ? Item.Top : Item.Bottom
                    y: dockTop ? 16 : Math.max(16, parent.height - height - 16)
                    focus: true
                    onTyped: (text) => home.homeKbType(text)
                    onBackspace: home.homeKbBackspace()
                    onEnter: home.homeKbEnter()
                    onTab: { if (!Gamescope.shellFocused()) Gamescope.fakeTapKey(0xff09) }
                    onClosed: home.homeKeyboardOpen = false
                }
                Rectangle {
                    anchors.horizontalCenter: homeKb.horizontalCenter
                    anchors.bottom: homeKb.dockTop ? undefined : homeKb.top
                    anchors.bottomMargin: 8
                    anchors.top: homeKb.dockTop ? homeKb.bottom : undefined
                    anchors.topMargin: 8
                    width: homeKbHint.implicitWidth + 32
                    height: 36
                    radius: 18
                    color: Theme.fade(Theme.surface, 0.9)
                    border.width: 1
                    border.color: Theme.glassRim
                    Text {
                        id: homeKbHint
                        anchors.centerIn: parent
                        text: qsTr("A types, X deletes, Y space, View tab, LB/RB move, Start enter, B closes, Guide + X shows or hides it")
                        color: Theme.textDim
                        font.family: Theme.font
                        font.pixelSize: Theme.textSmall
                    }
                }
            }
        }
        onLoaded: item.forceActiveFocus()
    }

    // ---- Notices over a game: drawn by gamescope above everything, no input ----
    Window {
        id: notifier
        flags: Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus
               | Qt.WindowTransparentForInput
        color: "transparent"
        x: 0; y: 0
        width: home.width
        height: home.height
        visible: !Ui.desktopMode && Gamescope.available
        Component.onCompleted: Gamescope.registerNotifier(notifier)
        Item {
            width: 1920
            height: 1080
            anchors.centerIn: parent
            scale: Math.min(notifier.width / width, notifier.height / height)
            LayoutMenu { id: gameLayoutMenu; anchors.fill: parent }
            Toasts { id: gameToasts; anchors.fill: parent; bar: home.guideOpen ? Theme.barHeight : 0 }
            VolumeOsd { id: gameVolumeOsd; anchors.fill: parent }
        }
        // Idle: drawn over everything, the console's own screens and games.
        Rectangle {
            anchors.fill: parent
            color: "black"
            opacity: home.idleStage === 2 ? 1 : home.idleStage === 1 && home.idleBrightness < 0 ? 0.6 : 0
            Behavior on opacity { NumberAnimation { duration: home.idleStage ? 1500 : 150 } }
        }
    }

    // ---- Guide overlay: gamescope draws this window above the game ----------
    Window {
        id: overlay
        // Never activated by mapping; Gamepad gives it focus while the Guide is
        // open. Transparent to the pointer: the console's own clicks on a
        // game's setup window (under the start screen) must reach it.
        flags: Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus
               | Qt.WindowTransparentForInput
        color: "transparent"
        // Same size as the screen without asking for fullscreen (which would
        // also request activation). Mapped for the whole session; gamescope
        // shows it only while the Guide is open.
        x: 0; y: 0
        width: home.width
        height: home.height
        visible: !Ui.desktopMode && Gamescope.available
        Component.onCompleted: Gamescope.registerOverlay(overlay)

        // Black under the launch screen while a window switch settles, then
        // faded out over the game (F21).
        Rectangle {
            id: transitionCover
            anchors.fill: parent
            color: "black"
            opacity: (home.launchCover || home.switchCover) ? 1 : 0
            visible: opacity > 0 && !home.guideOpen && !home.overlayPowerOpen && !home.overlayGameLink && !home.overlayKeyboardOpen
            // In at once (from clear), out slowly (from black).
            Behavior on opacity { NumberAnimation { duration: transitionCover.opacity > 0.5 ? 240 : 0; easing.type: Easing.OutCubic } }
        }
        LaunchScreen {
            visible: !Ui.desktopMode && (home.launchCover || home.stopCover) && !home.guideOpen && !home.overlayPowerOpen && !home.overlayGameLink && !home.overlayKeyboardOpen
            sounds: false
            width: stage.width
            height: stage.height
            anchors.centerIn: parent
            scale: home.uiScale
            game: home.runningGame
            mode: home.stopCover ? "stopping" : "starting"
            stage: home.running && home.running.stage ? home.running.stage : ""
            detail: home.running && home.running.detail ? home.running.detail : ""
            HintBar {
                id: cancelHint2
                visible: home.canCancelLaunch
                anchors { right: parent.right; bottom: parent.bottom; rightMargin: rise; bottomMargin: rise }
                hints: [{ button: "b", text: qsTr("Cancel") }]
            }
        }
        Item {
            visible: home.guideOpen   // nothing to render while hidden
            width: stage.width
            height: stage.height
            anchors.centerIn: parent
            scale: home.uiScale
            GuideMenu {
                id: guideMenu
                anchors.fill: parent
                shell: home
                game: home.runningGame
            }
        }
        Item {
            visible: home.overlayPowerOpen
            width: stage.width
            height: stage.height
            anchors.centerIn: parent
            scale: home.uiScale
            PowerMenu {
                id: overlayPowerMenu
                anchors.fill: parent
                shell: home
                onClosedOverlay: home.closeOverlayPowerMenu()
                inOverlay: true
            }
        }
        Loader {
            id: overlayLinkLoader
            active: !!home.overlayGameLink
            visible: active
            width: stage.width
            height: stage.height
            anchors.centerIn: parent
            scale: home.uiScale
            sourceComponent: home.overlayGameLink && home.overlayGameLink.browser ? browserOverGame : linkOverGame
            Component {
                id: browserOverGame
                BrowserPage { shell: home; onBackOverride: () => home.closeGameLink() }
            }
            Component {
                id: linkOverGame
                GameLinkPage {
                    shell: home
                    url: home.overlayGameLink ? home.overlayGameLink.url : ""
                    gameTitle: home.overlayGameLink ? home.overlayGameLink.title : ""
                    onBackOverride: () => home.closeGameLink()
                }
            }
            onLoaded: item.forceActiveFocus()
        }
        Loader {
            id: overlayKeyboardLoader
            active: home.overlayKeyboardOpen
            visible: active
            width: stage.width
            height: stage.height
            anchors.centerIn: parent
            scale: home.uiScale
            sourceComponent: Component {
                FocusScope {
                    id: kbScope
                    focus: true
                    OnScreenKeyboard {
                        id: ovKb
                        canFlipDock: true
                        anchors.horizontalCenter: parent.horizontalCenter
                        scale: parent.width > 0 ? Math.min(1, (parent.width - 24) / width) : 1
                        transformOrigin: dockTop ? Item.Top : Item.Bottom
                        y: dockTop ? 16 : Math.max(16, parent.height - height - 16)
                        focus: true
                        onTyped: (text) => Gamescope.fakeText(text)
                        onBackspace: Gamescope.fakeTapKey(0xff08)
                        onEnter: Gamescope.fakeTapKey(0xff0d)
                        // Connect's password field takes no keys when reached by Tab:
                        // the daemon clicks the next field instead.
                        onTab: {
                            if (home.runningId !== "system:ubisoft-client") {
                                Gamescope.fakeTapKey(0xff09)
                                return
                            }
                            Backend.call("library.clientNextField", { provider: "ubisoft" }, (moved, err) => {
                                if (!moved) Gamescope.fakeTapKey(0xff09)
                            })
                        }
                        onClosed: home.closeOverlayKeyboard()
                    }
                }
            }
            onLoaded: item.forceActiveFocus()
        }
    }
}
