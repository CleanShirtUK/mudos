import QtQuick
import Mudos

// Take the guide's metal sheet and shade it like its title band so white
// panel text stays legible. Liquid uses the same refraction as Glass.
Item {
    id: panel
    property real radius: Theme.radiusLarge
    property bool solid: true
    readonly property bool blade: Theme.layout === "blades"

    Glass {
        anchors.fill: parent
        visible: !panel.blade
        radius: panel.radius
        solid: panel.solid
    }
    Loader {
        anchors.fill: parent
        active: panel.blade
        sourceComponent: Component {
            ShaderEffect {
                readonly property color tint: Theme.accent
                readonly property real w: width
                readonly property real h: height
                readonly property real time: 0
                fragmentShader: "qrc:/shaders/bladesmetal.frag.qsb"
                Rectangle {
                    anchors.fill: parent
                    gradient: Gradient {
                        GradientStop { position: 0; color: Theme.fade(Theme.background, 0.64) }
                        GradientStop { position: 1; color: Theme.fade(Theme.background, 0.82) }
                    }
                    border.color: Theme.glassRim
                }
                Rectangle { anchors.right: parent.right; height: parent.height; width: 5; color: Theme.accent }
            }
        }
    }
}
