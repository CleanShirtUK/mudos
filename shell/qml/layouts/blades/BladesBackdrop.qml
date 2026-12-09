import QtQuick
import Mudos

// Glossy coloured plastic, in the flavour's colour.
ShaderEffect {
    readonly property color tint: Theme.accent
    readonly property real w: width
    readonly property real h: height
    readonly property real time: 0
    fragmentShader: "qrc:/shaders/bladesurface.frag.qsb"
}
