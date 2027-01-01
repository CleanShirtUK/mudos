import QtQuick
import Mudos

// Pairing a phone or computer with the console, and the ones that are: behind
// the pages that show it (never drawn). `load(true)` opens pairing with a
// one-time code, a fresh one each time it runs out; `stop()` closes it.
Item {
    id: link
    visible: false
    property var shell
    property var confirm               // its page's ConfirmDialog
    property bool shown: true          // the page is on screen: the code is kept fresh
    property var status: ({})
    property int secondsLeft: 0
    signal answered(var err)
    readonly property string timeLeft: Math.floor(secondsLeft / 60) + ":" + String(secondsLeft % 60).padStart(2, "0")

    function load(fresh) {
        Backend.call(fresh ? "companion.startPairing" : "companion.status", {}, (r, e) => {
            if (!link) return
            link.answered(e || "")
            if (e || !r) return
            link.status = r
            link.secondsLeft = r.pairExpires || 0
        })
    }
    function stop() { Backend.call("companion.stopPairing", {}) }
    Component.onCompleted: load(true)

    Timer {   // count down; a fresh code when this one runs out
        interval: 1000
        repeat: true
        running: link.shown
        onTriggered: {
            if (link.secondsLeft > 0) link.secondsLeft--
            else link.load(true)
        }
    }
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method === "companion.paired") {
                link.shell.toast(qsTr("%1 paired. Open the page on it to send files.").arg(params.name), "good", "", "paired")
                link.load(true)       // the code was used: offer another
            } else if (method === "companion.changed") {
                link.status = Object.assign({}, link.status, { devices: params.devices })
                if (link.shown && params.pairPin === "") link.load(true)
            } else if (method === "remote.changed") {
                link.load(false)      // a device's SSH keys can have changed
            } else if (method === "companion.received") {
                link.shell.toast(qsTr("Received %1").arg(params.name), "info")
            }
        }
    }

    readonly property var devices: Array.prototype.slice.call(status.devices || [])
    function lastUsed(d) { return d.lastSeen ? qsTr("Last used %1").arg(Format.ago(d.lastSeen)) : qsTr("Paired %1").arg(Format.ago(d.added)) }
    function remove(d) {
        if (d.sshKeysError) {      // which keys would stay is not known: the console refuses
            link.shell.toast(qsTr("%1 The device is still paired.").arg(d.sshKeysError), "bad")
            return
        }
        const keys = d.sshKeys || []
        const go = withKeys => Busy.run("companion-device:" + d.id, qsTr("Removing %1…").arg(d.name),
                                        "companion.removeDevice", { deviceId: d.id, removeKeys: withKeys })
        const again = qsTr("It has to be paired again before it can send files.")
        if (!keys.length)
            confirm.ask(qsTr("Remove %1?").arg(d.name), again, qsTr("Remove"), () => go(false))
        else
            confirm.ask(qsTr("Remove %1?").arg(d.name),
                        again + " " + qsTr("It can also control this console from a computer (remote access), with: %1.").arg(keys.map(k => k.name).join(", ")),
                        qsTr("Remove, and end remote access"), () => go(true), true, "",
                        qsTr("Remove, keep remote access"), () => go(false))
    }
    readonly property var deviceRows: devices.map(d => ({
        text: d.name, detail: link.lastUsed(d), busy: Busy.text("companion-device:" + d.id), action: () => link.remove(d),
    }))
}
