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
    visible: opacity > 0

    property bool homeReady: false
    readonly property real maxWait: 30000      // never longer than this
    readonly property real started: Date.now()
    property real now: started
    readonly property real elapsed: now - started
    property bool showRecovery: Boot.reason !== ""
    property bool done: false
    signal finished()
    signal recoveryChosen()

    // ---- ready? ----------------------------------------------------------------
    // A store is settled once its first pass (sign-in check, library read) is
    // over, whatever came of it, and none is running. When the network comes up
    // late, the stores are asked again and waited for.
    readonly property var providers: Backend.connected ? Backend.providers : []
    readonly property var busy: providers.filter(p => p.available && (!p.settled || p.busy))
    property real onlineAt: Boot.online ? started : 0
    readonly property bool settledOnline: Boot.online && onlineAt > 0 && now - onlineAt > 1200
    readonly property bool ready: homeReady && Backend.connected && providers.length > 0
                                  && busy.length === 0 && settledOnline
    Connections {
        target: Boot
        function onOnlineChanged() {
            if (!Boot.online || splash.done) return
            splash.onlineAt = Date.now()
            if (Backend.connected) Backend.call("library.refresh", {})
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
    opacity: done ? 0 : 1
    Behavior on opacity { NumberAnimation { duration: 450; easing.type: Easing.InOutQuad } }

    // ---- View + Menu held: recovery ------------------------------------------------
    property var held: ({})
    Keys.onPressed: (event) => {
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
        event.accepted = true
    }
    Timer {
        id: holdTimer
        interval: 1000
        onTriggered: { splash.showRecovery = true; splash.recoveryChosen() }
    }

    // ---- what it looks like -------------------------------------------------------
    Rectangle { anchors.fill: parent; color: "#0b0d12" }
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
        BusyDots { anchors.horizontalCenter: parent.horizontalCenter; scale: splash.height / 1080 }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: {
                if (!Backend.connected || !splash.homeReady) return "Starting…"
                if (!Boot.online) return "Connecting to the network…"
                const signing = splash.busy.filter(p => p.needsAccount).map(p => p.name)
                if (signing.length) return "Signing in to " + signing.join(", ") + "…"
                if (splash.busy.length) return "Reading " + splash.busy.map(p => p.name).join(", ") + "…"
                return "Starting…"
            }
            color: "#8a93a3"
            font.family: "Noto Sans"
            font.pixelSize: Math.round(splash.height * 0.022)
        }
    }
}
