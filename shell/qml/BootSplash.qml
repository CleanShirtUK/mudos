import QtQuick
import Mudos

// The boot splash, continued: Plymouth shows the same frame from the first
// moment of the boot and leaves it on screen for the shell (mudos-session),
// so this must match it exactly: the logo at 11% of the screen's height,
// centred, on the same ground (see system/plymouth/mudos/mudos.script). It
// stays until the console is really ready: the home screen built, the
// network up, every store signed in and its library read. Then it fades into
// home. Holding View + Menu while it shows opens recovery.
FocusScope {
    id: splash
    anchors.fill: parent
    z: 1000
    visible: splashOpacity > 0 || fallbackWarning !== ""

    property bool homeReady: false
    readonly property real maxWait: 30000      // never longer than this
    readonly property real started: Date.now()
    property real now: started
    readonly property real elapsed: now - started
    property bool showRecovery: Boot.reason !== ""
    property bool done: false
    property string fallbackWarning: Boot.trialFallbackError
        ? qsTr("The fallback start could not be saved. Recovery may appear again next time.")
        : ""
    property real splashOpacity: done && !playing ? 0 : 1
    Behavior on splashOpacity { NumberAnimation { duration: splash.liquid ? 150 : 450; easing.type: Easing.InOutQuad } }
    signal finished()
    signal recoveryChosen()

    // ---- ready? ----------------------------------------------------------------
    // A store is settled once its first pass (sign-in check, library read) is
    // over, whatever came of it, and none is running. When the network comes up
    // late, the stores are asked again and waited for.
    readonly property var providers: Backend.connected ? Backend.providers : []
    // One without an account has nothing to sign in to or read.
    readonly property var busy: providers.filter(p => p.available && (!p.settled || p.busy) && !(p.needsAccount && !p.account))
    // Set, never bound: bound, it became `started` the moment a late network
    // came up, and home opened before the stores were asked again.
    property real onlineAt: 0
    readonly property bool settledOnline: Boot.online && onlineAt > 0 && now - onlineAt > 1200
    // Home's spaces drawn once behind it (Motion.warmed), waited for (up to
    // 15 s): a smooth first visit matters more than a quick boot, which is rare.
    readonly property bool warmDone: Motion.warmed || elapsed > 15000
    // No network at all: nothing to sign in to, so home opens sooner. Wi-Fi is
    // up about a second after the shell starts on the Steam Deck; a slow one
    // gets the rest. One that comes up in time is waited for as usual.
    readonly property real offlineWait: 10000
    readonly property bool offline: !Boot.online && elapsed > offlineWait
    readonly property bool ready: homeReady && Backend.connected && providers.length > 0 && warmDone
                                  && (offline || (busy.length === 0 && settledOnline))
    Connections {
        target: Boot
        function onOnlineChanged() {
            // The first connection only: the stores were asked without one,
            // whether home is open by now or not. Later drops are theirs.
            if (!Boot.online || (splash.done && splash.onlineAt > 0)) return
            splash.onlineAt = Date.now()
            if (Backend.connected) Backend.call("library.refresh", {})
        }
        function onTrialFallbackFailed(code) {
            splash.fallbackWarning = qsTr("The fallback start could not be saved. Recovery may appear again next time.")
        }
    }
    onReadyChanged: if (ready) finish()
    Timer {   // the clock, and the cap
        interval: 250
        repeat: true
        running: !splash.done
        onTriggered: {
            splash.now = Date.now()
            if (splash.elapsed > splash.maxWait && splash.homeReady) splash.finish()
        }
    }
    function finish() {
        if (done || showRecovery) return
        done = true
        console.info("boot: ready after", Math.round(elapsed), "ms")
        // A start only counts as good (boot-pending cleared, a kernel trial
        // kept) once the console's services answered (v1 review P1-4).
        if (Backend.connected) Boot.finished()
        else {
            splash.bootUnconfirmed = true
            console.warn("boot: splash done without console services; start not confirmed yet")
        }
        if (liquid) {
            playing = true
            Motion.booting = false
            Motion.lines("intro")
            Motion.cue("boot", { direction: "right" })
            // (An animation group reads its targets as it starts.)
            const p = barSpot()
            dropX.to = p.x; dropY.to = p.y
            finale.start()
        }
        finished()
    }
    property bool bootUnconfirmed: false
    Connections {
        target: Backend
        function onConnectedChanged() {
            if (Backend.connected && splash.bootUnconfirmed) {
                splash.bootUnconfirmed = false
                console.info("boot: console services answered; start confirmed")
                Boot.finished()
            }
        }
    }
    // splashVisuals owns the fade-out so fallbackBanner stays visible after done.

    // ---- Liquid: the wait shows the lines, the finish is the boot ------------------
    // Plymouth's frame first, exactly; then the ground clears to show the lines
    // drawing in as the stores settle (home is hidden until the finish). At
    // the finish the logo melts into a drop of glass that flies to the top
    // bar and becomes it (LiquidTabs), and home arrives (Motion.cue("boot")).
    readonly property bool liquid: Motion.full && Theme.layout === "liquid" && !Boot.reason
    property bool playing: false
    // The lines stay dark and still behind the boot screen, as the splash
    // before it; at the finish they come up as orbit's login (Motion.lines).
    Component.onCompleted: {
        if (Boot.online) onlineAt = started
        if (liquid) { Motion.booting = true; Motion.lines("dark") }
    }
    readonly property bool waitShown: liquid && homeReady && elapsed > 900 && !done
    readonly property real settledShare: providers.length ? 1 - busy.length / providers.length : 0
    // Where the top bar's capsule starts, in this item.
    function barSpot() {
        const st = Ui.liquidStage
        if (!st) return Qt.point(width * 0.1, height * 0.08)
        return st.mapToItem(splash, Theme.margin + 46, 40 + 46)
    }
    SequentialAnimation {
        id: finale
        ParallelAnimation {
            NumberAnimation { target: ground; property: "opacity"; to: 0; duration: Motion.ms(380); easing.type: Easing.OutQuad }
            NumberAnimation { target: logo; property: "opacity"; to: 0; duration: Motion.ms(260) }
            NumberAnimation { target: drop; property: "size"; to: drop.rest * 1.35; duration: Motion.ms(220); easing.type: Easing.OutCubic }
        }
        ParallelAnimation {
            NumberAnimation { id: dropX; target: drop; property: "cx"; duration: Motion.ms(320); easing.type: Easing.InOutCubic }
            NumberAnimation { id: dropY; target: drop; property: "cy"; duration: Motion.ms(320); easing.type: Easing.InOutCubic }
            NumberAnimation { target: drop; property: "size"; to: 92 * (splash.height / 1080) ; duration: Motion.ms(320); easing.type: Easing.InOutCubic }
        }
        NumberAnimation { target: drop; property: "opacity"; to: 0; duration: Motion.ms(160) }
        PropertyAction { target: splash; property: "playing"; value: false }
    }
    Connections {
        target: Motion
        function onSettled() {
            if (!finale.running) return
            finale.stop(); ground.opacity = 0; logo.opacity = 0; drop.opacity = 0; splash.playing = false
        }
    }

    // ---- View + Menu held: recovery ------------------------------------------------
    property var held: ({})
    onDoneChanged: if (done) { holdTimer.stop(); held = ({}) }
    Keys.onPressed: (event) => {
        if (splash.done) return
        if (event.key === Buttons.select || event.key === Buttons.start) {
            held[event.key] = true
            if (held[Buttons.select] && held[Buttons.start]) holdTimer.restart()
        }
        event.accepted = true
    }
    Keys.onReleased: (event) => {
        if (event.isAutoRepeat) return
        delete held[event.key]
        holdTimer.stop()
        if (!splash.done) event.accepted = true
    }
    Timer {
        id: holdTimer
        interval: 1000
        onTriggered: { splash.showRecovery = true; splash.recoveryChosen() }
    }

    // ---- what it looks like -------------------------------------------------------
    Item {
        id: splashVisuals
        anchors.fill: parent
        visible: splash.splashOpacity > 0
        opacity: splash.splashOpacity

        Rectangle {
            id: ground
            anchors.fill: parent
            color: "#0b0d12"
            opacity: splash.waitShown ? 0 : 1
            Behavior on opacity { enabled: !finale.running; NumberAnimation { duration: 1400; easing.type: Easing.InOutSine } }
        }
        // The drop the logo becomes (Liquid): it breathes while the console waits.
        LiquidGlass {
            id: drop
            visible: splash.liquid && opacity > 0
            readonly property real rest: logo.height * 2.1
            property real size: rest
            property real cx: splash.width / 2
            property real cy: splash.height / 2
            x: cx - width / 2
            y: cy - height / 2
            width: size * breath
            height: size * breath
            radius: width / 2
            bevel: width / 2
            refraction: 60
            aberration: 1.2
            frost: 3
            shine: 1.4
            tint: Theme.fade(Theme.accent, 0.18)
            opacity: splash.waitShown || finale.running ? 1 : 0
            Behavior on opacity { enabled: !finale.running; NumberAnimation { duration: 900 } }
            property real breath: 1
            SequentialAnimation on breath {
                running: splash.waitShown
                loops: Animation.Infinite
                NumberAnimation { to: 1.05; duration: 1600; easing.type: Easing.InOutSine }
                NumberAnimation { to: 0.97; duration: 1600; easing.type: Easing.InOutSine }
            }
        }
        Image {
            id: logo
            source: "qrc:/qt/qml/Mudos/assets/boot-logo.png"
            // Integer sizes and positions, rounded as Plymouth's script does.
            height: Math.floor(splash.height * 0.11)
            width: Math.floor(sourceSize.width * height / sourceSize.height)
            x: Math.floor((splash.width - width) / 2)
            y: Math.floor((splash.height - height) / 2)
            smooth: true
            mipmap: true
        }
        // Only when it takes a while: what it is waiting for, faded in below.
        Column {
            anchors { horizontalCenter: parent.horizontalCenter; top: logo.bottom; topMargin: splash.height * 0.08 }
            spacing: splash.height * 0.02
            opacity: splash.elapsed > 2500 && !splash.done && !splash.showRecovery ? 1 : 0
            Behavior on opacity { NumberAnimation { duration: 600 } }
            BusyDots { anchors.horizontalCenter: parent.horizontalCenter; scale: splash.height / 1080; visible: !splash.liquid }
            Item {   // over the lines (Liquid), on a pill of glass: nothing on the bare wallpaper
                anchors.horizontalCenter: parent.horizontalCenter
                width: waitText.implicitWidth + (splash.liquid ? 56 : 0)
                height: waitText.implicitHeight + (splash.liquid ? 24 : 0)
                LiquidGlass { anchors.fill: parent; visible: splash.liquid; frost: 8 }
                Text {
                    id: waitText
                    anchors.centerIn: parent
                    text: {
                        if (!Backend.connected || !splash.homeReady) return "Starting…"
                        if (!Boot.online) return "Connecting to the network…"
                        const signing = splash.busy.filter(p => p.needsAccount).map(p => p.name)
                        if (signing.length) return "Signing in to " + signing.join(", ") + "…"
                        if (splash.busy.length) return "Reading " + splash.busy.map(p => p.name).join(", ") + "…"
                        return "Starting…"
                    }
                    color: splash.liquid ? "white" : "#8a93a3"
                    font.family: "Noto Sans"
                    font.pixelSize: Math.round(splash.height * 0.022)
                }
            }
        }
    }
    // Persistent warning when accepting the intended fallback kernel fails.
    Rectangle {
        id: fallbackBanner
        objectName: "trialFallbackBanner"
        visible: splash.fallbackWarning !== ""
        anchors {
            horizontalCenter: parent.horizontalCenter
            bottom: parent.bottom
            bottomMargin: Math.round(splash.height * 0.05)
        }
        width: Math.min(parent.width * 0.85, fallbackLabel.implicitWidth + 56)
        height: fallbackLabel.implicitHeight + 28
        radius: 14
        color: "#e61a1e26"
        border.color: "#f5b864"
        border.width: 2
        Text {
            id: fallbackLabel
            anchors.centerIn: parent
            width: Math.min(implicitWidth, splash.width * 0.8)
            wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter
            text: splash.fallbackWarning
            color: "#eceff4"
            font.family: "Noto Sans"
            font.pixelSize: Math.max(18, Math.round(splash.height * 0.022))
        }
    }
}
