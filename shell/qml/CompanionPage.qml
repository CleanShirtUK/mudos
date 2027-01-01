import QtQuick
import QtQuick.Controls
import Mudos

// Pair a phone or computer to send files to the console's Inbox. Opening the
// page shows a one-time pairing code; leaving it closes pairing again.
SubPage {
    id: page
    title: qsTr("Files from phone or computer")
    category: "remote"
    hints: (status.devices || []).length ? [{ button: "a", text: qsTr("Remove") }, { button: "b", text: qsTr("Back") }]
                                               : [{ button: "b", text: qsTr("Back") }]
    readonly property var status: link.status
    readonly property int secondsLeft: link.secondsLeft

    loading: !loaded   // P8: dots until the daemon first answers
    onRetry: () => link.load(true)
    CompanionLink { id: link; shell: page.shell; confirm: confirm; shown: page.visible; onAnswered: err => page.answered(err) }
    StackView.onRemoved: link.stop()

    Backing { quiet: true; target: pairing; padding: pairing.inset }
    Row {
        id: pairing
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
                focus: true
                items: link.deviceRows
            }
        }
    }
    ConfirmDialog { id: confirm; parent: page; anchors.fill: parent; returnFocus: devices }
}
