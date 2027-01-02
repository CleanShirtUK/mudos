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
    Behavior on splashOpacity { NumberAnimation { duration: splash.liquid ? 150 : 240; easing.type: Easing.OutCubic } }
    signal finished()
    signal recoveryChosen()

    // ---- ready? ----------------------------------------------------------------
    // A store is settled once its first pass (sign-in check, library read) is
    // over, whatever came of it, and none is running. When the network comes up
    // late, the stores are asked again and waited for.
    readonly property var providers: Backend.connected ? Backend.providers : []
    // One without an account has nothing to sign in to or read.
    readonly property var busy: providers.filter(p => p.available && (!p.settled || p.busy) && !(p.needsAccount && !p.account))
    // Services shown in the per-service boot checklist (settled ones keep their checkmark).
    readonly property var checklistProviders: providers.filter(p => p.available && !(p.needsAccount && !p.account))
    readonly property bool showChecklist: Backend.connected && homeReady && Boot.online && checklistProviders.length > 0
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
    // the finish it all fades together and home arrives (Motion.cue("boot")).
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
    SequentialAnimation {
        id: finale
        ParallelAnimation {
            NumberAnimation { target: ground; property: "opacity"; to: 0; duration: Motion.ms(240); easing.type: Motion.curve }
            NumberAnimation { target: logo; property: "opacity"; to: 0; duration: Motion.ms(240); easing.type: Motion.curve }
            NumberAnimation { target: drop; property: "opacity"; to: 0; duration: Motion.ms(240); easing.type: Motion.curve }
        }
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
        // A drop of glass behind the logo (Liquid): it breathes while the console waits.
        LiquidGlass {
            id: drop
            visible: splash.liquid && opacity > 0
            readonly property real rest: logo.height * 2.1
            anchors.centerIn: parent
            width: rest * breath
            height: width
            radius: width / 2
            bevel: width / 2
            refraction: 32
            aberration: 0.3
            frost: 3
            shine: 1.1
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
            BusyDots { anchors.horizontalCenter: parent.horizontalCenter; scale: splash.height / 1080; visible: !splash.liquid && !splash.showChecklist }
            Item {   // over the lines (Liquid), on a pill of glass: nothing on the bare wallpaper
                visible: !splash.showChecklist
                anchors.horizontalCenter: parent.horizontalCenter
                width: waitText.implicitWidth + (splash.liquid ? 56 : 0)
                height: waitText.implicitHeight + (splash.liquid ? 24 : 0)
                LiquidGlass { anchors.fill: parent; visible: splash.liquid; frost: 8 }
                Text {
                    id: waitText
                    anchors.centerIn: parent
                    text: {
                        if (!Backend.connected || !splash.homeReady) return qsTr("Starting…")
                        if (!Boot.online) return qsTr("Connecting to the network…")
                        return qsTr("Starting…")
                    }
                    color: splash.liquid ? "white" : "#8a93a3"
                    font.family: "Noto Sans"
                    font.pixelSize: Math.round(splash.height * 0.022)
                }
            }
            Item {   // per-service checklist once online and home is ready
                visible: splash.showChecklist
                anchors.horizontalCenter: parent.horizontalCenter
                width: checklistCol.implicitWidth + (splash.liquid ? 56 : 0)
                height: checklistCol.implicitHeight + (splash.liquid ? 32 : 0)
                LiquidGlass { anchors.fill: parent; visible: splash.liquid; frost: 8 }
                Column {
                    id: checklistCol
                    anchors.centerIn: parent
                    spacing: Math.max(8, Math.round(splash.height * 0.011))
                    Repeater {
                        model: splash.showChecklist ? splash.checklistProviders : []
                        delegate: Row {
                            id: svcRow
                            required property var modelData
                            readonly property bool waiting: !modelData.settled || !!modelData.busy
                            readonly property int iconSize: Math.max(16, Math.round(splash.height * 0.022))
                            spacing: Math.max(10, Math.round(splash.height * 0.012))
                            Item {
                                width: svcRow.iconSize
                                height: svcRow.iconSize
                                anchors.verticalCenter: parent.verticalCenter
                                Canvas {
                                    id: spinner
                                    anchors.fill: parent
                                    visible: svcRow.waiting
                                    onPaint: {
                                        const ctx = getContext("2d")
                                        ctx.reset()
                                        const lw = Math.max(2, Math.round(width * 0.14))
                                        const r = (Math.min(width, height) - lw) / 2
                                        const cx = width / 2, cy = height / 2
                                        ctx.lineWidth = lw
                                        ctx.lineCap = "round"
                                        ctx.strokeStyle = splash.liquid ? "rgba(255,255,255,0.22)" : "rgba(138,147,163,0.22)"
                                        ctx.beginPath()
                                        ctx.arc(cx, cy, r, 0, Math.PI * 2)
                                        ctx.stroke()
                                        ctx.strokeStyle = splash.liquid ? "#ffffff" : "#8a93a3"
                                        ctx.beginPath()
                                        ctx.arc(cx, cy, r, -Math.PI / 2, Math.PI)
                                        ctx.stroke()
                                    }
                                    RotationAnimator on rotation {
                                        from: 0; to: 360; duration: 900; loops: Animation.Infinite
                                        running: svcRow.waiting && splash.visible && !splash.done
                                    }
                                }
                                Text {
                                    anchors.centerIn: parent
                                    visible: !svcRow.waiting
                                    text: "\u2713"
                                    color: Theme.good
                                    font.family: "Noto Sans"
                                    font.pixelSize: svcRow.iconSize
                                    font.bold: true
                                }
                            }
                            Text {
                                anchors.verticalCenter: parent.verticalCenter
                                text: svcRow.modelData.name || svcRow.modelData.id || ""
                                color: svcRow.waiting ? (splash.liquid ? "white" : "#8a93a3") : (splash.liquid ? "white" : "#c8d0dc")
                                font.family: "Noto Sans"
                                font.pixelSize: Math.round(splash.height * 0.022)
                            }
                        }
                    }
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
