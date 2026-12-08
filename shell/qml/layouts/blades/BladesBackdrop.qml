import QtQuick
import Mudos

// Pale and bright: a soft grey-white field with broad beams of light falling
// across it, tinted faintly by the flavour.
Rectangle {
    gradient: Gradient {
        GradientStop { position: 0.0; color: Qt.tint("#f4f6f7", Theme.fade(Theme.accent, 0.06)) }
        GradientStop { position: 0.7; color: Qt.tint("#c9d0d5", Theme.fade(Theme.accent, 0.10)) }
        GradientStop { position: 1.0; color: Qt.tint("#a9b3ba", Theme.fade(Theme.accent, 0.14)) }
    }
    Repeater {
        model: [{ x: 0.15, w: 0.22, a: 0.55 }, { x: 0.48, w: 0.12, a: 0.35 }, { x: 0.72, w: 0.3, a: 0.4 }]
        Rectangle {
            required property var modelData
            x: parent.width * modelData.x
            y: -parent.height * 0.3
            width: parent.width * modelData.w
            height: parent.height * 1.6
            rotation: 24
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0; color: Qt.rgba(1, 1, 1, 0) }
                GradientStop { position: 0.5; color: Qt.rgba(1, 1, 1, modelData.a) }
                GradientStop { position: 1; color: Qt.rgba(1, 1, 1, 0) }
            }
        }
    }
}
