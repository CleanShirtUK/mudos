import QtQuick
import Mudos

// "Ⓐ Play": a controller glyph and what it does here.
Row {
    id: hint
    required property string button   // "a", "b", "x", ...
    property string text: ""
    property color ink: Theme.textDim
    spacing: 12

    // Every button is drawn the same way: a flat key, square or round as the
    // theme's corners are. The face buttons are told apart by their letter's
    // colour, as on the controller.
    Rectangle {   // the two bumpers (or triggers), said once: this is the left one
        visible: hint.button === "bumpers" || hint.button === "triggers"
        anchors.verticalCenter: parent.verticalCenter
        width: cap.width; height: 40
        radius: cap.radius
        color: cap.color
        Text {
            anchors.centerIn: parent
            text: Buttons.label(hint.button === "triggers" ? "lt" : "lb")
            color: glyph.color
            font: glyph.font
        }
    }
    Rectangle {
        id: cap
        anchors.verticalCenter: parent.verticalCenter
        readonly property bool face: ["a", "b", "x", "y"].indexOf(hint.button) >= 0
        // Menu and View carry drawn icons, not words.
        readonly property bool small: hint.button === "start" || hint.button === "select"
        readonly property bool drawn: small && !Gamepad.keyboard && Gamepad.style !== "nintendo"
        width: (face || small) && glyph.text.length < 3 ? 40 : Math.max(52, glyph.implicitWidth + (Theme.panes ? 16 : 20))
        height: 40
        radius: Theme.corner(20)
        color: Theme.bladed ? "#b0161b1e" : Theme.neutralButton
        readonly property color tone: ({ a: "#3f9a2c", b: "#c8261d", x: "#2463b8", y: "#e2b41a" })[hint.button] || "black"
        gradient: Theme.bladed && face ? ball : null
        Gradient {   // Blades: the glossy button itself
            id: ball
            GradientStop { position: 0.0; color: Qt.lighter(cap.tone, 1.55) }
            GradientStop { position: 0.5; color: cap.tone }
            GradientStop { position: 1.0; color: Qt.darker(cap.tone, 1.7) }
        }
        Text {
            id: glyph
            visible: !cap.drawn
            anchors.centerIn: parent
            text: Buttons.label(hint.button === "bumpers" ? "rb" : hint.button === "triggers" ? "rt" : hint.button)
            color: cap.face && Theme.bladed ? "#ffffff" : cap.face ? Qt.lighter(Buttons.color(hint.button), 1.35) : Theme.glyph
            font.family: Theme.panes ? Theme.headingFont : Theme.font
            font.pixelSize: Theme.panes ? Theme.textSmall : cap.face && text.length < 3 ? 24 : 18
            font.weight: Theme.panes ? Theme.labelWeight : Font.Bold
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
        color: hint.ink
        font.family: Theme.font
        font.pixelSize: Theme.textSmall
    }
}
