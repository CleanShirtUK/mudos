import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Window
import Mudos

Window {
    id: home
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
    property bool guideOpen: false
    // From "Play" until gamescope shows the game itself (its window, or a
    // question for the player), the start screen covers everything else: the
    // console behind, progress boxes, dialogs the console answers by itself.
    readonly property bool launchCover: runningId !== "" && Gamescope.gameInFront && !Gamescope.gameShown
    // Gamescope draws the overlay window above the game: the Guide, or the start screen.
    readonly property bool overlayShown: guideOpen || launchCover
    onOverlayShownChanged: Gamescope.setOverlayShown(overlay, overlayShown)

    function jobFor(gameId) {
        const jobs = Backend.jobs
        for (let i = jobs.length - 1; i >= 0; i--)
            if (jobs[i].gameId === gameId && (jobs[i].state === "queued" || jobs[i].state === "running"))
                return jobs[i]
        return null
    }
    function toast(text, kind) { toasts.show(text, kind || "info") }
    // Friends on every network (social.overview), kept current for Tools and the Guide.
    property var social: ({ networks: [], friends: [], unread: 0, ready: false })
    readonly property int friendsOnline: (social.friends || []).filter(f => f.state === "ingame" || f.state === "online").length
    function loadSocial() { Backend.call("social.overview", {}, (r, err) => { if (!err) home.social = r }) }
    function openSocial() {
        if (runningId && (guideOpen || Gamescope.gameInFront)) goHome()
        stack.pop(null)
        if (homePage) homePage.showTab(4)     // the Friends space
        else push(Qt.resolvedUrl("SocialPage.qml"), { shell: home })
    }
    // A friend's news: over the game while one is in front, else on the console.
    function socialToast(p) {
        const inGame = runningId !== "" && Gamescope.gameInFront && Gamescope.available
        let text = p.text
        if (inGame && (p.kind === "message" || p.kind === "invite")) text += "  ·  Guide › Friends"
        const kind = p.kind === "invite" || p.kind === "achievement" ? "good" : "info"
        if (inGame) gameToasts.show(text, kind)
        else toasts.show(text, kind)
    }
    // A failure the player can act on: in full, until dismissed (not a toast that fades).
    function notice(title, body) { notices.show(title, body) }
    function gameTitle(gameId) { const g = gameId ? Backend.games.get(gameId) : null; return g && g.title ? g.title : "The game" }
    // One of the top-level tabs (0 Home, 1 Library, 2 Available, 3 Tools, 4 System).
    function showTab(i) { stack.pop(null); if (homePage) homePage.showTab(i) }

    // Asked to start and not answered yet (saves coming down, a prefix made):
    // a second press must not ask again.
    property string startingId: ""
    function launch(gameId) {
        if (runningId === gameId) { resumeGame(); return }
        if (runningId) { toast("Quit " + runningGame.title + " first", "warn"); return }
        if (startingId) return
        startingId = gameId
        Backend.call("library.launch", { gameId: gameId }, function (result, error) {
            home.startingId = ""
            if (error) notice(gameTitle(gameId) + " did not start", error)
        })
    }
    // Installing a game that a PC port or recompilation also plays asks which:
    // the game itself (its emulator, or the PC game) or one of the ports.
    function install(gameId) {
        Backend.call("ports.forGame", { gameId: gameId }, function (ports, error) {
            if (error || !ports || !ports.length) { installGame(gameId); return }
            const g = Backend.games.get(gameId) || {}
            const pc = !["romm", "emulation"].includes(g.provider)
            installChoice.title = g.title || ""
            installChoice.returnFocus = home.activeFocusItem
            installChoice.choose({
                label: "Install", current: "",
                choices: [{ value: "", text: pc ? "The game itself" : "The game, in its emulator",
                            detail: Format.bytes(g.downloadSize) }]
                         .concat(ports.map(p => ({ value: p.slug, text: p.project, detail: portKind(p, pc) }))),
                pick: (slug) => { if (slug) installPort(gameId, slug); else installGame(gameId) }
            })
        })
    }
    function portKind(port, pc) {
        return port.installed ? "Installed" : pc ? "PC port" : port.how === "pick" ? "Recompilation" : "PC port"
    }
    function installGame(gameId) {
        Backend.call("library.install", { gameId: gameId }, function (result, error) {
            if (error) notice(gameTitle(gameId) + " cannot be installed", error)
            else toast("Added to downloads")
        })
    }
    // A port to play the game with, built on its files; Play uses it from then on.
    function installPort(gameId, slug) {
        Backend.call("ports.installFor", { gameId: gameId, slug: slug }, function (result, error) {
            if (error) notice(gameTitle(gameId) + " cannot be installed", error)
            else toast("Added to downloads")
        })
    }
    function resumeGame() {
        if (!runningId) return
        closeGuide(false)
        Backend.call("library.setFrozen", { frozen: false })
        Gamescope.gameInFront = true
        Gamepad.passthrough = true
    }
    function goHome() {
        // Leave the game suspended and show the console.
        Gamescope.gameInFront = false
        closeGuide(true)
    }
    // The running game opened a web page: show it over the game (which keeps
    // running, e.g. waiting for a sign-in to be approved); B goes back.
    function showGameLink(params) {
        closeGuide(true)
        Gamescope.gameInFront = false
        Gamepad.passthrough = false
        if (autoPointer) { autoPointer = false; Gamepad.mouseMode = false }
        push(Qt.resolvedUrl("GameLinkPage.qml"), { shell: home, url: params.url, gameTitle: params.title })
    }
    function quitGame() {
        closeGuide(false)
        Backend.call("library.quit", {})
    }
    function openGuide() {
        if (Gamescope.gameInFront) {
            Backend.call("library.setFrozen", { frozen: true })
            guideOpen = true
            Gamepad.target = overlay
            Gamepad.passthrough = false
            guideMenu.forceActiveFocus()
        } else if (runningId) {
            resumeGame()          // Guide at home with a game suspended goes back to it
        } else {
            stack.pop(null)       // Guide at home: back to the top of Home
            if (homePage) homePage.showTab(0)
        }
    }
    function closeGuide(stayHome) {
        if (!guideOpen) return
        guideOpen = false
        Gamepad.target = home
        Qt.callLater(Gamepad.focusTarget)   // once the window is actually shown
        Gamepad.passthrough = !stayHome && Gamescope.gameInFront
    }

    // Pointer the console turned on for a game's setup: off again when the
    // daemon says the setup is done (Guide can still turn it on by hand).
    property bool autoPointer: false
    onRunningChanged: {
        Gamescope.quietWindows = running && running.quiet ? running.quiet : []
        if (autoPointer && running && running.gameId && !running.pointer) {
            autoPointer = false
            Gamepad.mouseMode = false
        }
    }

    onRunningIdChanged: {
        Gamescope.game = runningId
        if (runningId) {
            Gamescope.gameInFront = true
            Gamepad.passthrough = true
            // A store client's sign-in or a port's first-run setup: mouse-only
            // windows, so the controller drives the pointer.
            if (running.pointer) {
                autoPointer = true
                Gamepad.mouseMode = true
                toast("Stick moves the pointer, A clicks. Guide › Controller as mouse turns it off.")
            }
        } else {
            closeGuide(true)
            autoPointer = false
            Gamepad.mouseMode = false
            Gamepad.passthrough = false
            }
    }

    // First start: the onboarding page, once the console service answers.
    property bool onboardingChecked: false
    function checkOnboarding() {
        if (onboardingChecked || !Backend.connected || !bootSplash.done) return
        onboardingChecked = true
        Backend.call("system.onboarding", {}, (r, err) => {
            if (!err && r && !r.done) push(Qt.resolvedUrl("OnboardingPage.qml"), { shell: home })
        })
    }
    Connections {
        target: Backend
        function onConnectedChanged() { home.checkOnboarding(); if (Backend.connected) home.loadSocial() }
    }

    property var homePage: null
    Component { id: homeComponent; HomePage { shell: home } }
    function buildHome() {
        homePage = stack.replace(null, homeComponent, {}, StackView.Immediate)
        bootSplash.homeReady = true
        if (Backend.previewValue("TAB") || Backend.previewValue("OPEN") || Backend.previewValue("SEQ")) previewOpen.start()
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
            const step = home.previewSteps[home.previewStep]
            if (!step) { stop(); console.info("preview: done"); return }
            stack.pop(null, StackView.Immediate)
            guidePreview.active = false
            if (powerMenu.visible) powerMenu.close()
            if (step.tab !== undefined && step.tab !== "") home.showTab(parseInt(step.tab))
            if (step.open) home.push(Qt.resolvedUrl(step.open), Object.assign({ shell: home }, step.props || {}))
            if (step.guide) guidePreview.active = true
            if (step.power) powerMenu.open()
            // A function of the page or something in it (its search keyboard, its options)
            if (step.call) Qt.callLater(() => {
                const find = (item) => {
                    if (!item) return null
                    if (typeof item[step.call] === "function") return item
                    for (const child of item.children || []) { const hit = find(child); if (hit) return hit }
                    return null
                }
                const target = find(stack.currentItem)
                if (target) target[step.call](); else console.warn("preview: no", step.call)
            })
            console.info("preview: step", home.previewStep)
        }
    }
    property bool built: false
    onFrameSwapped: if (!built) {
        built = true
        console.info("boot: first frame")   // the splash, continuing Plymouth's
        Qt.callLater(buildHome)
    }

    Component.onCompleted: {
        Gamescope.registerHome(home)
        Gamepad.target = home
        Qt.callLater(Gamepad.focusTarget)   // once the window is actually shown
        if (bootSplash.showRecovery) recovery.forceActiveFocus()
        else bootSplash.forceActiveFocus()
    }

    Connections {
        target: Gamepad
        function onGuidePressed() {
            // What decides what Guide does, for the journal (_COMM=mudos-shell).
            console.info("guide: running", home.runningId || "-", "inFront", Gamescope.gameInFront,
                         "shown", Gamescope.gameShown, "guideOpen", home.guideOpen,
                         "overlay", Gamescope.available, "powerMenu", powerMenu.visible)
            if (powerMenu.visible) powerMenu.close()
            else if (home.guideOpen) home.resumeGame()
            else home.openGuide()
        }
        function onGuideHeld() { home.guideOpen || powerMenu.open() }
    }
    Connections {
        target: Backend
        function onError(message) { home.toast(message, "bad") }
        function onNotification(method, params) {
            if (method === "social.changed") home.social = params
            else if (method === "social.toast") home.socialToast(params)
            else if (method === "achievements.unlocked")
                home.socialToast({ kind: "achievement", text: "Achievement unlocked  ·  " + params.name })
            if (method === "notice") home.notice(params.title || "", params.text || "")
            if (method === "saves.conflict")
                home.notice(params.title + ": saves changed in two places",
                            params.message + " Nothing was overwritten. Choose which to keep on the game's page, under Cloud saves.")
            if (method === "game.failed") home.notice((params.title || home.gameTitle(params.gameId)) + " did not start", params.error)
            // A device asks to stream: ask for its PIN (on the home screen; not over a game).
            if (method === "streaming.pairingRequested" && !home.runningId && !pairing.visible) pairing.open(params)
            if (method === "game.openUrl" && params.gameId === home.runningId) home.showGameLink(params)
            if (method === "job.changed" && params.state === "done" && params.kind === "install")
                home.toast(params.title + " is ready to play", "good")
            else if (method === "job.changed" && params.state === "failed")
                home.notice(params.title + (params.kind === "install" ? " was not installed" : ": something went wrong"),
                            params.error)
        }
    }

    // ---- the console UI, authored at 1920x1080 and scaled to the output ----
    Item {
        id: stage
        width: 1920
        height: 1080
        anchors.centerIn: parent
        scale: Math.min(home.width / width, home.height / height)

        Backdrop { anchors.fill: parent }
        StackView {
            id: stack
            anchors.fill: parent
            focus: true
            onDepthChanged: Ui.pagesOpen = Math.max(0, depth - 1)
            // Home is built after the first frame, which is the boot splash:
            // the splash is on screen at once, home is ready behind it.
            initialItem: Item {}
            // Pages settle in like liquid: a fade with a slight swell.
            pushEnter: Transition {
                ParallelAnimation {
                    NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Theme.normal; easing.type: Easing.OutCubic }
                    NumberAnimation { property: "scale"; from: 1 + Theme.pageSwell; to: 1; duration: Theme.normal; easing.type: Easing.OutCubic }
                }
            }
            pushExit: Transition {
                ParallelAnimation {
                    NumberAnimation { property: "opacity"; from: 1; to: 0; duration: Theme.normal; easing.type: Easing.OutCubic }
                    NumberAnimation { property: "scale"; from: 1; to: 1 - Theme.pageSwell * 0.66; duration: Theme.normal; easing.type: Easing.OutCubic }
                }
            }
            popEnter: Transition {
                ParallelAnimation {
                    NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Theme.normal; easing.type: Easing.OutCubic }
                    NumberAnimation { property: "scale"; from: 1 - Theme.pageSwell * 0.66; to: 1; duration: Theme.normal; easing.type: Easing.OutCubic }
                }
            }
            popExit: Transition {
                ParallelAnimation {
                    NumberAnimation { property: "opacity"; from: 1; to: 0; duration: Theme.normal; easing.type: Easing.OutCubic }
                    NumberAnimation { property: "scale"; from: 1; to: 1 + Theme.pageSwell; duration: Theme.normal; easing.type: Easing.OutCubic }
                }
            }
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

        LaunchScreen {
            anchors.fill: parent
            game: home.runningGame
            visible: home.launchCover   // the overlay's copy covers the rest; this one the console
        }

        PowerMenu { id: powerMenu; anchors.fill: parent; shell: home }
        PairingDialog { id: pairing; anchors.fill: parent; shell: home }
        NoticeDialog { id: notices; anchors.fill: parent; shell: home }
        OptionsSheet { id: installChoice; anchors.fill: parent }
        Toasts { id: toasts; anchors.fill: parent }

        Rectangle {   // daemon not reachable: say so instead of showing an empty library
            anchors.fill: parent
            visible: !Backend.connected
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

    function openPowerMenu() { powerMenu.open() }
    function openPairing(request) { pairing.open(request) }
    function focusContent() {
        if (stack.currentItem) stack.currentItem.forceActiveFocus()
        else stack.forceActiveFocus()
    }
    function push(component, props) { return stack.push(component, props || {}) }
    function pop() { if (stack.depth > 1) stack.pop() }

    // ---- starting up: the boot splash, and recovery when it is needed ---------
    BootSplash {
        id: bootSplash
        onFinished: { home.checkOnboarding(); home.focusContent() }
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

    // ---- Notices over a game: drawn by gamescope above everything, no input ----
    Window {
        id: notifier
        flags: Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus
               | Qt.WindowTransparentForInput
        color: "transparent"
        x: 0; y: 0
        width: home.width
        height: home.height
        visible: Gamescope.available
        Component.onCompleted: Gamescope.registerNotifier(notifier)
        Item {
            width: 1920
            height: 1080
            anchors.centerIn: parent
            scale: Math.min(notifier.width / width, notifier.height / height)
            Toasts { id: gameToasts; anchors.fill: parent }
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
        visible: Gamescope.available
        Component.onCompleted: Gamescope.registerOverlay(overlay)

        LaunchScreen {
            visible: home.launchCover && !home.guideOpen
            width: 1920
            height: 1080
            anchors.centerIn: parent
            scale: Math.min(overlay.width / width, overlay.height / height)
            game: home.runningGame
        }
        Item {
            visible: home.guideOpen   // nothing to render while hidden
            width: 1920
            height: 1080
            anchors.centerIn: parent
            scale: Math.min(overlay.width / width, overlay.height / height)
            GuideMenu {
                id: guideMenu
                anchors.fill: parent
                shell: home
                game: home.runningGame
            }
        }
    }
}
