import QtQuick
import Mudos

// Date and time, top right, as the cross bar shows them: small and light.
Row {
    id: row
    spacing: 24
    property date now: new Date()
    Timer {
        interval: (60 - new Date().getSeconds()) * 1000
        running: true; repeat: true
        onTriggered: { row.now = new Date(); interval = 60000 }
    }
    Repeater {
        model: Gamepad.controllers
        Text {
            required property var modelData
            anchors.verticalCenter: parent.verticalCenter
            text: "P" + (modelData.player + 1) + (modelData.battery >= 0 && !modelData.wired ? " " + modelData.battery + "%" : "")
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
        }
    }
    NetworkIcon { anchors.verticalCenter: parent.verticalCenter }
    Text {
        text: Qt.formatDate(row.now, "d/M") + "   " + Qt.formatTime(row.now, Qt.locale().timeFormat(Locale.ShortFormat))
        color: Theme.text
        font.family: Theme.font
        font.pixelSize: Theme.textBody
        font.weight: Font.Light
    }
}
