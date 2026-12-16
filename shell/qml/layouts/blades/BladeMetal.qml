import QtQuick
import Mudos

ShaderEffect {
    readonly property color tint: Theme.accent
    readonly property real w: width
    readonly property real h: height
    readonly property real time: 0
    fragmentShader: "qrc:/shaders/bladesmetal.frag.qsb"
}
