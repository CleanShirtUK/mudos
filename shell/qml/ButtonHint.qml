import QtQuick
import Mudos

// "Ⓐ Play": a controller glyph and what it does here.
Row {
    id: hint
    required property string button   // "a", "b", "x", ...
    property string text: ""
    spacing: 12

    Gel {
        id: cap
        anchors.verticalCenter: parent.verticalCenter
        readonly property bool face: ["a", "b", "x", "y"].indexOf(hint.button) >= 0
        // Menu and View are small round buttons with icons, not words.
        readonly property bool small: hint.button === "start" || hint.button === "select"
        readonly property bool drawn: small && Gamepad.style !== "nintendo"
        readonly property bool round: face || small
        width: round ? 40 : Math.max(56, glyph.implicitWidth + 20)
        height: 40
        radius: round ? 20 : Math.min(12, Theme.radius)
        material: Theme.gel.material === "brutal" ? "brutal" : "gel"
        chamfer: false
        // Face buttons in their colour; the rest smoked glass.
        tint: face ? Qt.darker(Buttons.color(hint.button), 1.15) : Theme.neutralButton
        Text {
            id: glyph
            visible: !cap.drawn
            anchors.centerIn: parent
            text: Buttons.label(hint.button)
            color: Theme.glyph
            style: Text.Raised
            styleColor: Theme.emboss
            font.family: Theme.font
            font.pixelSize: cap.round ? 22 : 18
            font.weight: Font.Bold
        }
        Column {   // Menu / Options: three bars
            visible: cap.drawn && hint.button === "start"
            anchors.centerIn: parent
            spacing: 3
            Repeater {
                model: 3
                Rectangle { width: 16; height: 2.5; radius: 1.25; color: Theme.glyph }
            }
        }
        Item {     // View / Share: two overlapping windows
            visible: cap.drawn && hint.button === "select"
            anchors.centerIn: parent
            width: 18; height: 15
            Rectangle {
                x: 0; y: 0; width: 12; height: 10; radius: 2
                color: "transparent"; border.width: 2; border.color: Theme.glyph
            }
            Rectangle {
                x: 6; y: 5; width: 12; height: 10; radius: 2
                color: Theme.neutralButton; border.width: 2; border.color: Theme.glyph
            }
        }
    }
    RollText {   // a new label for the same button rolls in (Liquid)
        anchors.verticalCenter: parent.verticalCenter
        text: hint.text
        color: Theme.textDim
        font.family: Theme.font
        font.pixelSize: Theme.textSmall
    }
}
