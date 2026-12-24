import QtQuick
import QtQuick.Controls
import Mudos

// Pair a phone or computer to send files to the console's Inbox. Opening the
// page shows a one-time pairing code; leaving it closes pairing again.
SubPage {
    id: page
    title: qsTr("Files from phone or computer")
    hints: (status.devices || []).length ? [{ button: "a", text: qsTr("Remove") }, { button: "b", text: qsTr("Back") }]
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
            } else if (method === "companion.received") {
                page.shell.toast(qsTr("Received %1").arg(params.name), "info")
            }
        }
    }

    Row {
        anchors { left: parent.left; right: parent.right; top: parent.top }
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
                        color: Theme.accent
                        font.family: Theme.font
                        font.pixelSize: Theme.textLarge
                        font.weight: Font.Bold
                        font.letterSpacing: 6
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
                text: qsTr("Scan the QR code with your phone, or open this address on a computer and enter the pairing code. "
                      + "You can send games, ROMs and BIOS files, manage saves and screenshots, and enter metadata or SSH keys. "
                      + "Paired devices stay authorised, so next time just open:")
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textBody
                wrapMode: Text.WordWrap
                lineHeight: 1.2
            }
            Text {
                text: page.status.url || ""
                color: Theme.accent
                font.family: Theme.font
                font.pixelSize: Theme.textLarge
                font.weight: Font.DemiBold
            }
            Text {
                text: "Paired devices"
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                visible: (page.status.devices || []).length > 0
            }
            MenuList {
                id: devices
                width: parent.width
                focus: true
                items: (page.status.devices || []).map(d => ({
                    text: d.name,
                    subtitle: "Paired " + Format.ago(d.added) + (d.lastSeen ? ", last used " + Format.ago(d.lastSeen) : ""),
                    detail: "Remove", busy: Busy.text("companion-device:" + d.id),
                    action: () => confirm.ask("Remove " + d.name + "?",
                                              "It will need to scan a new code to send files again.", "Remove",
                                              () => Busy.run("companion-device:" + d.id, qsTr("Removing %1…").arg(d.name), "companion.removeDevice", { deviceId: d.id }))
                }))
            }
        }
    }
    ConfirmDialog { id: confirm; parent: page; anchors.fill: parent; returnFocus: devices }
}
