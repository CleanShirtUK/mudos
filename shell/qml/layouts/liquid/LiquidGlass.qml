import QtQuick
import QtQuick.Window
import Mudos

// A piece of liquid glass refracting the scene behind it (Ui.liquidScene).
// Where there is no scene in this window (the Guide is a window of its own)
// it falls back to frosted white.
Item {
    id: glass
    property real radius: Math.min(width, height) / 2
    property real bevel: Math.min(44, Math.min(width, height) / 2)
    property real refraction: Theme.t.liquid ? Theme.t.liquid.refraction : 40
    property real aberration: Theme.t.liquid ? Theme.t.liquid.aberration : 0.5
    property real frost: 4
    property real shine: 1
    property color tint: Theme.fade(Theme.palettePrimary, 0.09)
    readonly property bool live: !!Ui.liquidScene && Ui.liquidScene.Window.window === glass.Window.window

    Loader {   // only in the window whose scene it reads
        anchors.fill: parent
        active: glass.live
        sourceComponent: lens
    }
    Component {
        id: lens
        ShaderEffect {
            readonly property size size: Qt.size(width, height)
            readonly property real dpr: glass.Window.window ? glass.Window.window.devicePixelRatio : 1
            readonly property size screen: Qt.size((glass.Window.width || 1920) * dpr, (glass.Window.height || 1080) * dpr)
            readonly property real flipY: GraphicsInfo.api === GraphicsInfo.OpenGL ? 1 : 0
            readonly property real pxScale: Math.min(screen.width / 1920, screen.height / 1080)
            readonly property real radius: glass.radius
            readonly property real bevel: glass.bevel
            readonly property real refraction: glass.refraction
            readonly property real aberration: glass.aberration
            readonly property real frost: glass.frost
            readonly property real shine: glass.shine
            readonly property color tint: glass.tint
            readonly property var scene: Ui.liquidScene
            fragmentShader: "qrc:/shaders/liquidglass.frag.qsb"
        }
    }
    Rectangle {   // without a scene: frosted
        anchors.fill: parent
        visible: !glass.live
        radius: Math.min(glass.radius, height / 2)
        color: Qt.rgba(0.12, 0.14, 0.18, 0.72)
        border.color: Qt.rgba(1, 1, 1, 0.4)
        Rectangle {
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: 2 }
            height: parent.height * 0.5
            radius: parent.radius
            gradient: Gradient {
                GradientStop { position: 0; color: Qt.rgba(1, 1, 1, 0.22) }
                GradientStop { position: 1; color: Qt.rgba(1, 1, 1, 0) }
            }
        }
    }
}
