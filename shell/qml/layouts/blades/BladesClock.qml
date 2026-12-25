import QtQuick
import Mudos

// The time, dark on the pale field.
Text {
    MinuteClock { id: clock }
    text: Format.time(clock.now)
    color: Theme.t.blades ? Theme.t.blades.ink : "#2a3138"
    font.family: Theme.font
    font.pixelSize: Theme.textLarge
    font.weight: Font.DemiBold
}
