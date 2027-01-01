import QtQuick
import Mudos

// What slides in from the right of the cross is on: the screen gone dark.
Rectangle {
    gradient: Gradient {
        orientation: Gradient.Horizontal
        GradientStop { position: 0; color: Qt.rgba(0.09, 0.09, 0.10, 0.94) }
        GradientStop { position: 0.25; color: Qt.rgba(0.07, 0.07, 0.08, 0.97) }
        GradientStop { position: 1; color: Qt.rgba(0.05, 0.05, 0.06, 0.98) }
    }
    Rectangle { width: 1; height: parent.height; color: Qt.rgba(1, 1, 1, 0.28) }
}
