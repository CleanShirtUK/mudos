import QtQuick
import Mudos

// "Ⓐ Play": a controller glyph and what it does here.
Row {
    id: hint
    required property string button   // "a", "b", "x", ...
    property string text: ""
    spacing: 12

    Gel {
        anchors.verticalCenter: parent.verticalCenter
        readonly property bool round: ["a", "b", "x", "y"].indexOf(hint.button) >= 0
        width: round ? 40 : Math.max(56, glyph.implicitWidth + 20)
        height: 40
        radius: round ? 20 : Math.min(12, Theme.radius)
        material: "gel"
        chamfer: false
        // Face buttons in their colour; the rest smoked glass.
        tint: round ? Qt.darker(Buttons.color(hint.button), 1.15) : Theme.neutralButton
        Text {
            id: glyph
            anchors.centerIn: parent
            text: Buttons.label(hint.button)
            color: Theme.glyph
            style: Text.Raised
            styleColor: Theme.emboss
            font.family: Theme.font
            font.pixelSize: parent.round ? 22 : 18
            font.weight: Font.Bold
        }
    }
    Text {
        anchors.verticalCenter: parent.verticalCenter
        text: hint.text
        color: Theme.textDim
        font.family: Theme.font
        font.pixelSize: Theme.textSmall
    }
}
