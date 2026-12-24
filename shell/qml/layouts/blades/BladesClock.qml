import QtQuick
import Mudos

// The time, dark on the pale field.
Text {
    id: clock
    property date now: new Date()
    Timer {
        interval: Format.toNextMinute()
        running: true; repeat: true
        onTriggered: { clock.now = new Date(); interval = Format.toNextMinute() }
    }
    text: Format.time(now)
    color: Theme.t.blades ? Theme.t.blades.ink : "#2a3138"
    font.family: Theme.font
    font.pixelSize: Theme.textLarge
    font.weight: Font.DemiBold
}
