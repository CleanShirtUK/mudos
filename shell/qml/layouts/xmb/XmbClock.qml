import QtQuick
import Mudos

// Date and time, top right, as the cross bar shows them: small and light.
Row {
    spacing: 24
    MinuteClock { id: clock }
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
    BatteryGauge { anchors.verticalCenter: parent.verticalCenter }
    NetworkIcon { anchors.verticalCenter: parent.verticalCenter }
    Text {
        text: Qt.formatDate(clock.now, "d/M") + "   " + Qt.formatTime(clock.now, Qt.locale().timeFormat(Locale.ShortFormat))
        color: Theme.text
        font.family: Theme.font
        font.pixelSize: Theme.textBody
        font.weight: Font.Light
    }
}
