import QtQuick
import QtQuick.Controls
import Mudos

// Pair a phone or computer to send files to the console's Inbox. Opening the
// page shows a one-time pairing code; leaving it closes pairing again.
SubPage {
    id: page
    title: "Manage files from your phone"
    hints: (status.devices || []).length ? [{ button: "a", text: "Remove" }, { button: "b", text: "Back" }]
                                         : [{ button: "b", text: "Back" }]
    property var status: ({})
    property int secondsLeft: 0

    function load(fresh) {
        Backend.call(fresh ? "companion.startPairing" : "companion.status", {}, (r, e) => {
            if (e) return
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
                page.shell.toast(params.name + " paired. Open the page on it to send files.", "good")
                page.load(true)       // the code was used: offer another
            } else if (method === "companion.changed") {
                page.status = Object.assign({}, page.status, { devices: params.devices })
            } else if (method === "companion.received") {
                page.shell.toast("Received " + params.name, "info")
            }
        }
    }

    Row {
        anchors { left: parent.left; right: parent.right; top: parent.top }
        spacing: 72

        Column {
            spacing: 20
            width: 420
            Rectangle {
                width: 420; height: 420
                radius: Theme.radius
                color: "white"
                Image {
                    anchors { fill: parent; margins: 24 }
                    source: page.status.pairUrl ? "image://qr/" + encodeURIComponent(page.status.pairUrl) : ""
                    sourceSize: Qt.size(372, 372)
                    smooth: false
                    fillMode: Image.PreserveAspectFit
                }
                BusyDots { anchors.centerIn: parent; visible: !page.status.pairUrl }
            }
            Text {
                width: parent.width
                text: page.status.pairUrl ? "Code changes in " + Math.floor(page.secondsLeft / 60) + ":"
                                              + String(page.secondsLeft % 60).padStart(2, "0")
                                          : page.status.running === false ? "The file service is not running." : ""
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                horizontalAlignment: Text.AlignHCenter
            }
        }

        Column {
            width: parent.width - 420 - 72
            spacing: 28
            Text {
                width: parent.width
                text: "Scan the code with your phone's camera. It opens a page where you can send games, "
                      + "ROMs and BIOS files to the console (it sorts them into your library), browse, download, "
                      + "rename or delete what is already on it (ROMs, saves, screenshots), and enter the keys "
                      + "for game info and artwork. Your phone stays paired, so next time just open:"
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
                    subtitle: "Paired " + Format.ago(d.added) + (d.lastSeen ? " · last used " + Format.ago(d.lastSeen) : ""),
                    detail: "Remove",
                    action: () => confirm.ask("Remove " + d.name + "?",
                                              "It will need to scan a new code to send files again.", "Remove",
                                              () => Backend.call("companion.removeDevice", { deviceId: d.id }))
                }))
            }
        }
    }
    ConfirmDialog { id: confirm; parent: page; anchors.fill: parent; returnFocus: devices }
}
