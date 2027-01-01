import QtQuick
import Mudos

// A slab of coloured glass, lit from above with a bright rim: what is chosen,
// where the theme is glass (Theme.glassy). It lies on a flat page, so there is
// nothing under it to bend (LiquidGlass does that, over a picture).
ShaderEffect {
    property real radius: Theme.radius
    property color tint: Theme.accent
    // How much of the colour its body keeps, dark enough for white words on any accent.
    readonly property real depth: 0.62
    readonly property size size: Qt.size(width, height)
    readonly property real corner: Math.min(radius, width / 2, height / 2)
    fragmentShader: "qrc:/shaders/glassblock.frag.qsb"
}
