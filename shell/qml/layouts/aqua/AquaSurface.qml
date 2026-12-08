import QtQuick
import Mudos

// A window's material: "pinstripe" or "metal" (brushed).
ShaderEffect {
    property string material: "pinstripe"
    readonly property real mode: material === "metal" ? 1 : 0
    readonly property real w: width
    readonly property real h: height
    fragmentShader: "qrc:/shaders/aquasurface.frag.qsb"
}
