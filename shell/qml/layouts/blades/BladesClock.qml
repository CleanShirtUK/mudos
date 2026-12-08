import QtQuick
import Mudos

// The time, dark on the pale field.
Text {
    id: clock
    property date now: new Date()
    Timer {
        interval: (60 - new Date().getSeconds()) * 1000
        running: true; repeat: true
        onTriggered: { clock.now = new Date(); interval = 60000 }
    }
    text: Qt.formatTime(now, Qt.locale().timeFormat(Locale.ShortFormat))
    color: Theme.t.blades ? Theme.t.blades.ink : "#2a3138"
    font.family: Theme.font
    font.pixelSize: Theme.textLarge
    font.weight: Font.DemiBold
}
