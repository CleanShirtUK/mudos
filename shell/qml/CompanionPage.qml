import QtQuick
import QtQuick.Controls
import Mudos

// Pair a phone or computer to send files to the console's Inbox. Opening the
// page shows a one-time pairing code; leaving it closes pairing again.
SubPage {
    id: page
    title: qsTr("Files from phone or computer")
    category: "phone"
    // Hard-edged, in Settings: Phone and streaming, this page's own row with its
    // code open under it, and Streaming's.
    readonly property bool flat: Theme.panes && bare
    StreamingMenu { id: streaming; visible: false; enabled: false; shell: page.shell; dialogParent: page }
    readonly property var flatRows: !flat ? [] : [{
        key: "files", text: qsTr("Files from phone or computer"), about: qsTr("Scan the code, or open the address in a browser."),
        panel: { qr: page.status.pairUrl || "", facts: [
            { label: qsTr("Address"), value: page.status.url || "—" },
            { label: qsTr("Pairing code"), value: page.status.pairPin || (page.status.running === false ? qsTr("The file service is not running.") : "—") },
            { label: qsTr("Code changes in"), value: page.status.pairUrl ? Math.floor(page.secondsLeft / 60) + ":" + String(page.secondsLeft % 60).padStart(2, "0") : "—" }] },
        rows: page.deviceRows.map(r => Object.assign({ value: r.detail, hint: qsTr("Remove") }, r)),
    }].concat(streaming.rows)
    hints: page.flat ? [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Back") }] : (status.devices || []).length ? [{ button: "a", text: qsTr("Remove") }, { button: "b", text: qsTr("Back") }]
                                         : [{ button: "b", text: qsTr("Back") }]
    property var status: ({})
    property int secondsLeft: 0

    loading: !loaded   // P8: dots until the daemon first answers
    onRetry: () => load(true)
    function load(fresh) {
        Backend.call(fresh ? "companion.startPairing" : "companion.status", {}, (r, e) => {
            if (!page.answered(e)) return
            page.status = r
            page.secondsLeft = r.pairExpires || 0
        })
    }
    Component.onCompleted: load(true)
    Component.onDestruction: if (page.bare) Backend.call("companion.stopPairing", {})
    onLoadedChanged: if (flat && loaded) Qt.callLater(() => flatList.openAt("files"))
    MenuList {
        id: flatList
        visible: page.flat
        focus: page.flat
        anchors.fill: parent
        items: page.flatRows
    }
    StackView.onRemoved: Backend.call("companion.stopPairing", {})

    Timer {   // count down; a fresh code when this one runs out
        interval: 1000
        repeat: true
        running: page.visible
        onTriggered: {
            if (page.secondsLeft > 0) page.secondsLeft--
            else page.load(true)
        }
    }
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method === "companion.paired") {
                page.shell.toast(qsTr("%1 paired. Open the page on it to send files.").arg(params.name), "good", "", "paired")
                page.load(true)       // the code was used: offer another
            } else if (method === "companion.changed") {
                page.status = Object.assign({}, page.status, { devices: params.devices })
                if (page.visible && params.pairPin === "") page.load(true)
            } else if (method === "remote.changed") {
                page.load(false)      // a device's SSH keys can have changed
            } else if (method === "companion.received") {
                page.shell.toast(qsTr("Received %1").arg(params.name), "info")
            }
        }
    }

    Backing { wanted: !page.flat; quiet: true; target: pairing; padding: pairing.inset }
    Row {
        id: pairing
        visible: !page.flat
        // The panel's edge in line with the title and the hints.
        readonly property int inset: Theme.boxed ? 40 : Theme.panes ? 24 : 0
        anchors { left: parent.left; right: parent.right; top: parent.top; margins: inset }
        spacing: 72

        Column {
            spacing: 16
            width: 340
            Rectangle {
                width: 340; height: 340
                radius: Theme.radius
                color: "white"
                Image {
                    anchors { fill: parent; margins: 20 }
                    source: page.status.pairUrl ? "image://qr/" + encodeURIComponent(page.status.pairUrl) : ""
                    sourceSize: Qt.size(300, 300)
                    smooth: false
                    fillMode: Image.PreserveAspectFit
                }
                Placeholder { anchors.fill: parent; shape: "card"; visible: !page.status.pairUrl }
            }
            Rectangle {
                visible: !!(page.status.pairPin)
                width: parent.width
                height: pinCol.implicitHeight + 24
                radius: Theme.radius
                color: Theme.surface
                Column {
                    id: pinCol
                    anchors.centerIn: parent
                    spacing: 4
                    Text {
                        anchors.horizontalCenter: parent.horizontalCenter
                        text: qsTr("Pairing code")
                        color: Theme.textDim
                        font.family: Theme.font
                        font.pixelSize: Theme.textSmall
                    }
                    Text {
                        anchors.horizontalCenter: parent.horizontalCenter
                        text: page.status.pairPin || ""
                        color: Theme.text
                        font.family: Theme.headingFont
                        font.pixelSize: Theme.textLarge
                        font.weight: Font.Bold
                        font.letterSpacing: Theme.panes ? 0 : 6
                    }
                }
            }
            Text {
                width: parent.width
                text: page.status.pairUrl ? qsTr("Code changes in %1:%2")
                                                .arg(Math.floor(page.secondsLeft / 60))
                                                .arg(String(page.secondsLeft % 60).padStart(2, "0"))
                                          : page.status.running === false ? qsTr("The file service is not running.") : ""
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                horizontalAlignment: Text.AlignHCenter
            }
        }

        Column {
            width: parent.width - 340 - 72
            spacing: 28
            Text {
                width: parent.width
                text: qsTr("Scan the code with your phone. On a computer, open this address in a web browser and type the pairing code:")
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.panes ? Theme.textSmall : Theme.textBody
                wrapMode: Text.WordWrap
                lineHeight: Theme.panes ? 1 : 1.2
            }
            Text {
                width: parent.width
                text: page.status.url || ""
                color: Theme.text
                wrapMode: Text.WrapAnywhere
                font.family: Theme.headingFont
                font.pixelSize: Theme.textLarge
                font.weight: Theme.headingWeight
            }
            Text {
                width: parent.width
                text: qsTr("There you can send games to the console, look after saves and screenshots, and type long passwords. The phone or computer must be on the same network.")
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.panes ? Theme.textSmall : Theme.textBody
                wrapMode: Text.WordWrap
                lineHeight: Theme.panes ? 1 : 1.2
            }
            Text {
                text: qsTr("Paired devices")
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                visible: (page.status.devices || []).length > 0
            }
            MenuList {
                id: devices
                backed: false
                width: parent.width
                focus: !page.flat
                items: page.deviceRows
            }
        }
    }
    readonly property var deviceRows: (page.status.devices || []).map(d => ({
        text: d.name,
        detail: d.lastSeen ? qsTr("Last used %1").arg(Format.ago(d.lastSeen)) : qsTr("Paired %1").arg(Format.ago(d.added)),
        busy: Busy.text("companion-device:" + d.id),
        action: () => {
            if (d.sshKeysError) {      // which keys would stay is not known: the console refuses
                page.shell.toast(qsTr("%1 The device is still paired.").arg(d.sshKeysError), "bad")
                return
            }
            const keys = d.sshKeys || []
            const remove = withKeys => Busy.run("companion-device:" + d.id, qsTr("Removing %1…").arg(d.name),
                                                "companion.removeDevice", { deviceId: d.id, removeKeys: withKeys })
            const again = qsTr("It has to be paired again before it can send files.")
            if (!keys.length)
                confirm.ask(qsTr("Remove %1?").arg(d.name), again, qsTr("Remove"), () => remove(false))
            else
                confirm.ask(qsTr("Remove %1?").arg(d.name),
                            again + " " + qsTr("It can also control this console from a computer (remote access), with: %1.").arg(keys.map(k => k.name).join(", ")),
                            qsTr("Remove, and end remote access"), () => remove(true), true, "",
                            qsTr("Remove, keep remote access"), () => remove(false))
        }
    }))
    ConfirmDialog { id: confirm; parent: page; anchors.fill: parent; returnFocus: page.flat ? flatList : devices }
}
